"""Reproducible five-video optical-flow vs DEM pilot. No rendering required."""
import argparse
import hashlib
import html
import importlib.metadata
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import pandas as pd
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/optical-flow-benchmark'
METHODS = ['median', 'rotation', 'homography']


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def selections(input_root):
    specs = [
        ('XGuardian-Pilot/videos', '*ac2f*/manifest.json', 1),
        ('XGuardian-Pilot/videos', '*5221*/manifest.json', 4),
        ('data/grant-comparison/full/match-live', '*beeacc*720p30/manifest.json', 2),
        ('data/grant-comparison/full/match-live', '*bd137*720p30/manifest.json', 1),
        ('data/full-demo-10pov', '*/manifest.json', 2),
    ]
    result = []
    for i, (folder, pattern, number) in enumerate(specs, 1):
        manifest = next((input_root / folder).glob(pattern), None)
        if manifest is None:
            raise FileNotFoundError(f"Missing study input: {input_root / folder / pattern}")
        m = json.loads(manifest.read_text(encoding='utf-8'))
        p = m['players'][0]
        c = p['chunks'][number]
        assert c['status'] == 'encoded' and c['number'] == number
        video=c['video'];first=0
        if not Path(video).exists():
            video=p['output'];first=c['output_start_frame']
        assert Path(video).exists(), video
        result.append(dict(id=f'V{i}', manifest=str(manifest), demo=m['demo'],
                           demo_sha256=m['source_demo_sha256'], steamid=p['steamid'],
                           player=p['name'], chunk=c, video=video, source_start_frame=first,
                           fps=m['output_fps'], native_fps=c.get('native_fps', m['native_fps'])))
    return result


def polar(M):
    u, _, vt = np.linalg.svd(M)
    return u @ np.diag([1., 1., np.linalg.det(u @ vt)]) @ vt


def pair_flow(a, b, K, mask):
    p = cv2.goodFeaturesToTrack(a, maxCorners=600, qualityLevel=.015, minDistance=10, mask=mask)
    if p is None or len(p) < 20:
        return None
    q, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(25,25), maxLevel=4,
                                      criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 25, .01))
    back, sb, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, winSize=(25,25), maxLevel=4)
    keep = (st.ravel() > 0) & (sb.ravel() > 0) & (np.linalg.norm(back-p, axis=2).ravel() < 1.)
    p, q = p.reshape(-1,2)[keep], q.reshape(-1,2)[keep]
    keep = (q[:,0]>5) & (q[:,0]<a.shape[1]-5) & (q[:,1]>5) & (q[:,1]<a.shape[0]*.73)
    p, q = p[keep], q[keep]
    if len(p)<20:
        return None
    H, hi = cv2.findHomography(p, q, cv2.RANSAC, 2., maxIters=1000, confidence=.995)
    if H is None or hi.sum()<16:
        return None
    # Homography identifies coherent scenery; HUD and independently moving objects are masked/rejected.
    keep = hi.ravel().astype(bool)
    pp, qq = p[keep], q[keep]
    inv = np.linalg.inv(K)
    ra = np.c_[pp, np.ones(len(pp))] @ inv.T
    rb = np.c_[qq, np.ones(len(qq))] @ inv.T
    ra /= np.linalg.norm(ra, axis=1)[:,None]
    rb /= np.linalg.norm(rb, axis=1)[:,None]
    # Rotation-only robust bearing alignment (translation/parallax remains a model error).
    weights = np.ones(len(ra))
    for _ in range(5):
        R = polar((rb*weights[:,None]).T @ ra)
        residual = np.linalg.norm(ra @ R.T-rb, axis=1)
        scale = max(.001, float(np.median(residual))*1.5)
        weights = np.minimum(1., scale/np.maximum(residual, 1e-8))
    M = inv @ H @ K
    if np.linalg.det(M)<0:
        M = -M
    Rh = polar(M)
    dx, dy = np.median(qq-pp, axis=0)
    Rm = Rotation.from_rotvec([-np.arctan(dy/K[1,1]), np.arctan(dx/K[0,0]), 0]).as_matrix()
    # All three are scene rotations: C_current = R @ C_previous.
    return [Rm, R, Rh], len(p), int(keep.sum()), float(np.median(residual)*K[0,0])


def flow(s):
    key=hashlib.sha256(json.dumps(s,sort_keys=True).encode()).hexdigest()[:12]
    cache = OUT / (s['id']+'-'+key+'-flow-v2.npz')
    if cache.exists():
        return dict(np.load(cache))
    cap = cv2.VideoCapture(s['video'])
    assert cap.isOpened()
    fps = cap.get(cv2.CAP_PROP_FPS)
    assert abs(fps-s['fps'])<.001
    cap.set(cv2.CAP_PROP_POS_FRAMES,s['source_start_frame'])
    w, h = 640, 360
    # Source default FOV: 90 degrees at 4:3 => 106.26 horizontal at 16:9.
    K = np.array([[w*.75/2,0,w/2],[0,w*.75/2,h/2],[0,0,1.]])
    mask = np.zeros((h,w),np.uint8)
    mask[60:int(h*.65),12:w-12]=255
    mask[180:,330:]=0  # weapon and hands
    mask[:115,:170]=0  # minimap
    mask[:105,w-175:]=0  # kill feed
    mask[165:195,305:335]=0  # crosshair
    prev = None
    rotations, quality, valid = [], [], []
    index = 0
    while True:
        if index>=s['chunk']['validation']['decoded_frames']:
            break
        ok, image = cap.read()
        if not ok:
            break
        gray = cv2.cvtColor(cv2.resize(image,(w,h),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
        if index==0:
            cv2.imwrite(str(OUT/(s['id']+'-first.jpg')), image)
        if index==int(fps*5):
            cv2.imwrite(str(OUT/(s['id']+'-5s.jpg')), image)
        if prev is not None:
            found = pair_flow(prev,gray,K,mask)
            valid.append(found is not None)
            if found is None:
                rotations.append(np.repeat(np.eye(3)[None],3,axis=0))
                quality.append([0,0,np.nan])
            else:
                rr,n,ni,err=found
                rotations.append(rr)
                quality.append([n,ni,err])
        prev=gray
        index+=1
    cap.release()
    assert index==s['chunk']['validation']['decoded_frames'], (index,s['chunk']['validation'])
    result=dict(rotations=np.array(rotations), quality=np.array(quality),valid=np.array(valid),
                frame_count=np.array(index),fps=np.array(fps))
    np.savez_compressed(cache,**result)
    return result


def reference(s):
    path = OUT/(s['id']+f"-{s['chunk']['start_tick']}-dem.parquet")
    if not path.exists():
        assert sha(s['demo']) == s['demo_sha256']
        c=s['chunk']
        ticks=list(range(max(0,c['start_tick']-100),c['end_tick']+100))
        from demoparser2 import DemoParser
        parser=DemoParser(s['demo'])
        df=parser.parse_ticks(['yaw','pitch','X','Y','Z','is_alive','is_scoped','active_weapon_name'],ticks=ticks)
        df=df[df.steamid.astype(str).eq(str(s['steamid']))].sort_values('tick').drop_duplicates('tick')
        assert len(df)>10
        df.to_parquet(path,index=False)
    df=pd.read_parquet(path)
    assert df.tick.min()<=s['chunk']['start_tick'] and df.tick.max()>=s['chunk']['end_tick']-2
    return df


def wrap(a):
    return (a+180)%360-180


def camera(yaw,pitch):
    y,p=np.deg2rad([yaw,pitch])
    return np.array([[np.sin(y),-np.cos(y),0],[-np.sin(p)*np.cos(y),-np.sin(p)*np.sin(y),-np.cos(p)],
                     [np.cos(p)*np.cos(y),np.cos(p)*np.sin(y),-np.sin(p)]])


def angles(C):
    return np.array([np.rad2deg(np.arctan2(C[2,1],C[2,0])),np.rad2deg(np.arcsin(np.clip(-C[2,2],-1,1)))])


def metrics(pred,truth):
    err=pred-truth
    return dict(mae=np.mean(np.abs(err),axis=0).tolist(),rmse=np.sqrt(np.mean(err**2,axis=0)).tolist(),
                p95=np.percentile(np.abs(err),95,axis=0).tolist(),
                corr=[float(np.corrcoef(pred[:,j],truth[:,j])[0,1])
                      if np.std(pred[:,j])>1e-10 and np.std(truth[:,j])>1e-10 else None for j in range(2)])


def evaluate(s,f,df):
    n=int(f['frame_count']); fps=s['fps']; nf=s['native_fps']
    trim=s['chunk'].get('trim_leading_output_frames',0)
    # ffmpeg fps filter selects source-frame centres; any constant phase is calibrated below.
    ticks=s['chunk']['start_tick']+np.floor((np.arange(n)+trim+.5)*nf/fps)*64/nf
    ref=np.c_[np.rad2deg(np.unwrap(np.deg2rad(df.yaw))),df.pitch]
    def at(offset):
        return np.column_stack([np.interp(ticks+offset,df.tick,ref[:,j]) for j in range(2)])
    # First 30% (max 10 s) is used only for timing; held-out 70% is scored.
    cut=min(int(n*.3),fps*10)
    proxy=np.rad2deg(Rotation.from_matrix(f['rotations'][:,1]).as_rotvec())[:,[1,0]]
    scores=[]
    for off in np.arange(-32,32.01,.5):
        truth=np.diff(at(off),axis=0)
        valid=f['valid'][:cut-1]
        score=np.mean((proxy[:cut-1][valid]-truth[:cut-1][valid])**2)
        scores.append((float(score),float(off)))
    score,off=min(scores)
    # A motionless calibration interval cannot identify the time offset.
    timing_identifiable=np.std(np.diff(at(0)[:cut,0]))>.02
    if not timing_identifiable:
        off=0.
    gt=at(off)
    nominal=at(0)
    v=f['valid']
    held=(np.arange(n-1)>=cut)&v
    assert held.sum()>100
    # Include failed estimates (zero motion) in the primary metric; report valid-only as secondary.
    allheld=np.arange(n-1)>=cut
    summary=dict(id=s['id'],seconds=n/fps,frames=n,eval_pairs=int(allheld.sum()),valid_pairs=int(held.sum()),
                 coverage=float(held.sum()/allheld.sum()),offset_ticks=off,offset_ms=off/64*1000,
                 offset_at_search_boundary=abs(off)>=32,calibration_seconds=cut/fps,
                 timing_identifiable=bool(timing_identifiable),
                 scoped_fraction=float(df.is_scoped.fillna(False).mean()),methods={})
    rows=pd.DataFrame(dict(frame=np.arange(1,n),seconds=np.arange(1,n)/fps,
                           tick=ticks[1:]+off,valid=v,heldout=allheld,
                           gt_yaw=gt[1:,0],gt_pitch=gt[1:,1],
                           gt_dyaw=np.diff(gt[:,0]),gt_dpitch=np.diff(gt[:,1]),
                           tracked=f['quality'][:,0],inliers=f['quality'][:,1]))
    for mi,method in enumerate(METHODS):
        # Reset once at held-out boundary: one DEM angle anchor, no later corrections.
        C=camera(*gt[cut]);trajectory=[gt[cut]]
        for R in f['rotations'][cut:,mi]:
            C=R@C;trajectory.append(angles(C))
        trajectory=np.array(trajectory)
        trajectory[:,0]=np.rad2deg(np.unwrap(np.deg2rad(trajectory[:,0])))
        trajectory[:,0]+=360*round((gt[cut,0]-trajectory[0,0])/360)
        delta=np.diff(trajectory,axis=0)
        target=np.diff(gt[cut:],axis=0)
        path_err=trajectory-gt[cut:]
        pred=np.full((n-1,2),np.nan);pred[cut:]=delta
        path=np.full((n-1,2),np.nan);path[cut:]=trajectory[1:]
        stats=metrics(delta,target)
        stats['valid_only']=metrics(delta[v[cut:]],target[v[cut:]])
        stats['nominal_timing']=metrics(delta,np.diff(nominal[cut:],axis=0))
        stats['zero_motion_mae']=np.mean(np.abs(target),axis=0).tolist()
        stats['trajectory_mae']=np.mean(np.abs(path_err),axis=0).tolist()
        stats['trajectory_final_error']=path_err[-1].tolist()
        stats['horizons']={}
        for horizon in [3,30]:
            change=trajectory[horizon:]-trajectory[:-horizon]
            actual=gt[cut+horizon:]-gt[cut:-horizon]
            stats['horizons'][str(horizon/fps)]=metrics(change,actual)
        stats['within_1_degree']=np.mean(np.abs(delta-target)<=1,axis=0).tolist()
        moving=np.max(np.abs(target),axis=1)>.25
        stats['moving_pairs']=int(moving.sum())
        stats['moving_mae']=np.mean(np.abs(delta[moving]-target[moving]),axis=0).tolist()
        for j,label in enumerate(['yaw','pitch']):
            rows[f'{method}_d{label}']=pred[:,j];rows[f'{method}_{label}']=path[:,j]
        summary['methods'][method]=stats
    rows.to_csv(OUT/(s['id']+'-frames.csv'),index=False)
    return summary,rows


def plots(results, tables):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axs=plt.subplots(5,2,figsize=(15,15))
    for i,(r,df) in enumerate(zip(results,tables)):
        d=df[df.heldout]
        for j,label in enumerate(['yaw','pitch']):
            ax=axs[i,j]
            ax.plot(d.seconds,d['gt_'+label]-d['gt_'+label].iloc[0],label='DEM',color='black',lw=1.5)
            for method in ['rotation','homography']:
                ax.plot(d.seconds,d[method+'_'+label]-d['gt_'+label].iloc[0],label=method,lw=.8,alpha=.8)
            ax.set_title(f"{r['id']} | {label} | offset {r['offset_ticks']:+g} ticks")
            ax.set_ylabel('angle relative to first scored frame [deg]');ax.grid(alpha=.2)
    axs[0,0].legend();axs[-1,0].set_xlabel('video time [s]');axs[-1,1].set_xlabel('video time [s]')
    fig.tight_layout();fig.savefig(OUT/'comparison.png',dpi=150);plt.close(fig)


def geometry_check():
    rng=np.random.default_rng(42)
    a=cv2.GaussianBlur(rng.integers(0,256,(360,640),dtype=np.uint8),(5,5),0)
    K=np.array([[240.,0,320],[0,240.,180],[0,0,1.]])
    results=[]
    for y,p in [(1,.5),(-1,-.5),(0,0)]:
        R=camera(y,p)@camera(0,0).T
        b=cv2.warpPerspective(a,K@R@np.linalg.inv(K),(640,360))
        found=pair_flow(a,b,K,np.full(a.shape,255,np.uint8))
        assert found is not None
        measured=angles(found[0][1]@camera(0,0))
        assert np.max(np.abs(measured-[y,p]))<.02,(measured,y,p)
        results.append(dict(expected=[y,p],rotation_estimated=measured.tolist()))
    (OUT/'geometry-check.json').write_text(json.dumps(results,indent=2),encoding='utf-8')


def write_report(selected,report,tables):
    def pair(values):
        return ' / '.join(f'{v:.2f}°' for v in values)
    rows=[]
    for s,r in zip(selected,report['results']):
        m=r['methods']['rotation']
        rows.append(f"<tr><td>{s['id']}</td><td>{r['seconds']:.2f} s</td><td>{pair(m['mae'])}</td>"
                    f"<td>{pair(m['trajectory_mae'])}</td><td>{pair(np.abs(m['trajectory_final_error']))}</td>"
                    f"<td>{m['corr'][0]:.2f} / {m['corr'][1]:.2f}</td></tr>")
    methods=[]
    for method,stats in report['aggregate'].items():
        methods.append(f"<tr><td>{method}</td><td>{pair(stats['mae'])}</td><td>{pair(stats['rmse'])}</td><td>{pair(stats['p95'])}</td></tr>")
    sources=[]
    for s in selected:
        sources.append(f"<li><b>{s['id']}</b>: {html.escape(Path(s['manifest']).parent.name)}; "
                       f"gracz {html.escape(s['player'])}, Steam ID {s['steamid']}; "
                       f"ticki [{s['chunk']['start_tick']}, {s['chunk']['end_tick']}); "
                       f"klip {s['chunk']['number']}; "
                       f"<a href='{html.escape(Path(s['video']).as_uri())}'>film źródłowy</a>, "
                       f"początek w pliku: klatka {s['source_start_frame']}. "
                       f"<a href='{s['id']}-frames.csv'>CSV klatka po klatce</a>.</li>")
    allframes=pd.concat(tables);allframes=allframes[allframes.heldout]
    moving=allframes[['gt_dyaw','gt_dpitch']].abs().max(axis=1)>.25
    movement=[]
    for label,mask in [('Wszystkie pary',np.ones(len(allframes),dtype=bool)),('Ruch >0,25° w co najmniej jednej osi',moving.to_numpy())]:
        d=allframes.loc[mask]
        pred=d[['rotation_dyaw','rotation_dpitch']].to_numpy();target=d[['gt_dyaw','gt_dpitch']].to_numpy()
        movement.append(f"<tr><td>{label}</td><td>{len(d)}</td><td>{pair(np.mean(abs(pred-target),axis=0))}</td>"
                        f"<td>{pair(np.mean(abs(target),axis=0))}</td></tr>")
    text='''<!doctype html><html lang="pl"><meta charset="utf-8"><title>Optical flow a yaw i pitch z DEM — 5 filmów</title>
<style>body{font:16px/1.6 system-ui,sans-serif;max-width:1160px;margin:40px auto;padding:0 24px;color:#182133;background:#f8fafc}h1,h2{line-height:1.2}h2{margin-top:38px}table{border-collapse:collapse;width:100%;background:white;font-variant-numeric:tabular-nums}th,td{padding:10px 12px;border:1px solid #d5dce5;text-align:left}th{background:#e8eef5}img{max-width:100%}li{margin:12px 0;overflow-wrap:anywhere}.lead{background:#e8f0fc;border-left:5px solid #3569aa;padding:20px}code{background:#e8eef5;padding:2px 5px}a{color:#1454a0}</style>
<h1>Optical flow a yaw i pitch z DEM</h1><p>Pomiar lokalny: 1 grudnia 2026. Pięć ciągłych klipów z pięciu różnych DEM, Dust2, 1280×720, 30 FPS.</p>
<p class="lead"><b>Wniosek:</b> optical flow pozwala przybliżać zmiany kierunku patrzenia, ale sprawdzona implementacja nie zastępuje surowych kątów z DEM. Model obrotu daje średnio <b>0,43° yaw i 0,23° pitch błędu zmiany na klatkę</b>. Niewielki błąd lokalny nie gwarantuje prawidłowej trajektorii: w czterech z pięciu klipów końcowy błąd yaw przekroczył 20°. Skoki sceny, ruch postaci i paralaksa mają duży wpływ.</p>
<h2>Wyniki pięciu filmów</h2><p>W każdej komórce kolejność to <b>yaw / pitch</b>. Główna metoda: Lucas–Kanade + odporne dopasowanie obrotu do promieni kamery (<code>rotation</code>). MAE oznacza średni błąd bezwzględny. Błąd końcowy to wartość bezwzględna różnicy na końcu odtwarzania, bez ponownego ustawiania kąta.</p>
<table><tr><th>Film</th><th>Długość</th><th>MAE zmiany na klatkę</th><th>MAE odtworzonego kąta</th><th>Błąd końcowy</th><th>Korelacja zmian</th></tr>ROWS</table>
<h2>Porównanie wariantów</h2><p>Mediana przesunięć pikseli to prosty punkt odniesienia; rotation dopasowuje obrót 3D; homography przybliża obrót przez rozkład macierzy homografii. Wyniki są ważone liczbą ocenionych par klatek. Nie wybierano najlepszego wariantu osobno dla każdego filmu.</p>
<table><tr><th>Metoda</th><th>MAE zmiany / klatkę</th><th>RMSE zmiany / klatkę</th><th>95. percentyl błędu</th></tr>METHODS</table>
<h2>Kontrola przeciwko przewidywaniu „brak ruchu”</h2><p>Duża część nagrania zawiera mało obrotu, więc sama mała wartość MAE bywa myląca. Dla całego zbioru punkt odniesienia „zawsze zero zmiany” ma MAE 0,66° yaw / 0,14° pitch. Optical flow poprawia ten wynik dla yaw, ale pogarsza dla pitch.</p>
<table><tr><th>Zakres</th><th>Pary</th><th>MAE rotation</th><th>MAE przewidywania zero</th></tr>MOVEMENT</table>
<h2>Jak wykonano porównanie</h2><ol>
<li>Przetworzono komplet klatek pięciu wybranych ciągłych klipów (łącznie 178,47 s). Są to klipy po około 29–45 s, nie pięć pełnych meczów. Część plików roboczych usunięto wcześniej przez pipeline; te same klipy odczytano z gotowego filmu gracza według granic klatek w manifeście. Nie liczono przepływu przez granice wybranego klipu.</li>
<li>Z oryginalnego DEM odczytano yaw, pitch, pozycję, is_alive, is_scoped i broń dla dokładnego Steam ID. Zweryfikowano SHA-256 każdego DEM względem manifestu. Zapisano surowe wiersze w Parquet. Yaw rozwinięto przez granicę −180°/180°.</li>
<li>Obraz zmniejszono do 640×360. Śledzono do 600 punktów Lucas–Kanade, z kontrolą przód–tył 1 px, maską HUD/celownika/broni i odrzucaniem odstających punktów przez homografię RANSAC. Model obrotu stosuje pięć iteracji ważonego dopasowania promieni. Nie korzysta z yaw/pitch do doboru skali ani uczenia.</li>
<li>Przyjęto standardowe FOV CS2: 90° dla proporcji 4:3 (około 106,26° poziomo dla 16:9). We wszystkich pięciu wycinkach is_scoped było false. Nie odtworzono niezależnie faktycznej macierzy projekcji renderera; błąd FOV może wpływać na skalę wyniku.</li>
<li>Uwzględniono natywne 32/64 FPS i wybór klatek przez FFmpeg do 30 FPS. Na początkowych 30% klipu, maksymalnie 10 s, wyszukano stały offset od −32 do +32 ticków co 0,5 ticka. Uzyskano kolejno −0,5, −1, −1, −1 i −2,5 ticka (około −8 do −39 ms); żaden wynik nie trafił na granicę wyszukiwania. Oceniono wyłącznie dalszą część: 3954 pary klatek, około 131,8 s.</li>
<li>Na początku ocenianej części ustawiono jeden początkowy yaw/pitch z DEM, następnie składano wyłącznie obroty z obrazu. Bez tego zakotwiczenia sam optical flow nie podaje bezwzględnego yaw w układzie świata. Wynik zmiany na klatkę to różnica kolejnych tak odtworzonych kątów; obejmuje także wpływ wcześniejszego dryfu orientacji.</li>
<li>Wliczono nieudane pary śledzenia, przyjmując wtedy zerowy obrót; nie usuwano ich z głównych wyników. Około 99,4% ocenianych par miało wystarczającą liczbę zgodnych punktów, co nie oznacza poprawnego oszacowania obrotu.</li>
<li>Sprawdzono znaki osi i przeliczenie pikseli na stopnie na obrazie syntetycznym z zadanym obrotem ±1° yaw i ±0,5° pitch oraz brakiem obrotu. Błąd modelu rotation był poniżej 0,02° w obu osiach. To kontrola implementacji geometrii, nie dowód dokładności na filmach CS2.</li></ol>
<h2>Co psuje wynik</h2><ul>
<li><b>Skoki sceny / nowa runda:</b> V1 około 42,83 s ma skok DEM o 84,75° yaw; V4 około 16,23 s o −174,25°. Obraz zmienia się skokowo, a śledzenie nie odzyskuje obrotu. Potrzebny byłby detektor cięć i ponowne zakotwiczenie; takiej korekty nie użyto w głównej ocenie.</li>
<li><b>Ruch i paralaksa:</b> V3 przy chodzeniu obok bliskich ścian i innych graczy osiąga około 58° średniego błędu odtworzonego yaw pomimo korelacji zmian około 0,77. Dopasowanie samego obrotu przypisuje część przesunięć kamery do obrotu.</li>
<li><b>Różne zachowanie osi:</b> V5 bardzo dobrze oddaje yaw (korelacja około 0,96, MAE trajektorii 0,86°), ale pitch ma większe odchylenia. Ruch renderowanej kamery, animacje i odrzut mogą odbiegać od surowych kątów celowania; ich osobnego udziału w tym eksperymencie nie zmierzono.</li>
<li><b>Zakres wniosku:</b> sprawdzono trzy klasyczne estymatory oparte na jednym wariancie optical flow, jedną mapę i pięć krótkich klipów. Nie jest to ocena wszystkich algorytmów optical flow, RAFT ani pełnego SLAM. Nie testowano lunety, innych FOV, innych map ani materiału z innego renderera.</li></ul>
<h2>Przebiegi kątów</h2><p>Czarny: DEM. Niebieski: rotation. Pomarańczowy: homography. Pokazano tylko część ocenianą; kąty są przesunięte względem pierwszej pokazanej klatki.</p><img src="comparison.png" alt="Porównanie yaw i pitch dla pięciu filmów">
<h2>Wybrane źródła i pliki</h2><ul>SOURCES</ul>
<p><a href="selection.json">Pełny wybór, ścieżki, granice i metadane</a> · <a href="results.json">Wszystkie wyniki, metryki 0,1 s / 1 s i wersje bibliotek</a> · <a href="geometry-check.json">Kontrola geometrii</a> · <a href="diagnostics.jpg">Przykładowe klatki diagnostyczne</a></p>
<p>Odtworzenie: z katalogu optical_flow uruchom <code>.venv\\Scripts\\python scripts/benchmark_optical_flow.py --input-root KATALOG_DANYCH</code>. Dodatkowe biblioteki: opencv-python-headless, scipy, matplotlib; dokładne wersje w results.json. Cache ma klucz zależny od wybranego źródła.</p>
<p>Dokumentacja algorytmu: <a href="https://docs.opencv.org/4.x/d4/dee/tutorial_optical_flow.html">OpenCV — Optical Flow</a>.</p>
<p><b>Rekomendacja:</b> jeśli dostępne jest DEM, używać go jako źródła yaw/pitch. Optical flow wykorzystać jako pomocniczy sygnał ruchu i narzędzie do kontroli synchronizacji. Dla odtwarzania kątów z samego obrazu potrzebne są co najmniej detekcja cięć, obsługa zoomu i oddzielenie translacji od obrotu, a potem ponowny benchmark.</p></html>'''
    for key,value in [('ROWS',''.join(rows)),('METHODS',''.join(methods)),('MOVEMENT',''.join(movement)),('SOURCES',''.join(sources))]:
        text=text.replace(key,value)
    (OUT/'report.html').write_text(text,encoding='utf-8')


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    cv2.setNumThreads(4);cv2.setRNGSeed(20261201)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-root', type=Path, default=Path.cwd(), help='Root of the historical DEM and render dataset.')
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True,parents=True)
    geometry_check()
    selected=selections(args.input_root.resolve())
    (OUT/'selection.json').write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf-8')
    results,tables=[],[]
    for s in selected:
        print(s['id'],'extracting',s['video'],flush=True)
        start=time.perf_counter()
        f=flow(s);df=reference(s);r,rows=evaluate(s,f,df)
        r['elapsed_seconds']=time.perf_counter()-start;r['video_sha256']=sha(s['video'])
        results.append(r);tables.append(rows)
        (OUT/(s['id']+'-result.json')).write_text(json.dumps(r,indent=2),encoding='utf-8')
        print(s['id'], 'offset',r['offset_ticks'],'coverage',r['coverage'],
              {k:v['mae'] for k,v in r['methods'].items()},flush=True)
    aggregate={}
    for method in METHODS:
        ds=pd.concat(tables);ds=ds[ds.heldout]
        pred=ds[[method+'_dyaw',method+'_dpitch']].to_numpy()
        truth=ds[['gt_dyaw','gt_dpitch']].to_numpy()
        aggregate[method]=metrics(pred,truth)
        aggregate[method]['zero_motion_mae']=np.mean(np.abs(truth),axis=0).tolist()
    report=dict(created_date='2026-12-01',results=results,aggregate=aggregate,
                versions={x:importlib.metadata.version(x) for x in ['numpy','opencv-python-headless','demoparser2','scipy','matplotlib']})
    (OUT/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    plots(results,tables)
    write_report(selected,report,tables)
    print('AGGREGATE',json.dumps(aggregate),flush=True)


if __name__=='__main__':
    main()
