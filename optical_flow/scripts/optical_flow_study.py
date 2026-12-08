"""Video-only camera-motion feature extraction and DEM-based validation.

Stages: prepare, extract --engine lk|raft, evaluate. Model inputs never include DEM.
All 30 FPS variants use every second frame of the same real 60 FPS master.
"""
import argparse
import hashlib
import html
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import pandas as pd
from scipy.spatial.transform import Rotation

from benchmark_optical_flow import camera, polar, selections, sha

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/optical-flow-benchmark-v2'
METHODS=['rotation','essential_hybrid']
ALGORITHM_VERSION=1


def save(path,data):
    def clean(x):
        if isinstance(x,dict):return {str(k):clean(v) for k,v in x.items()}
        if isinstance(x,(list,tuple)):return [clean(v) for v in x]
        if isinstance(x,np.ndarray):return clean(x.tolist())
        if isinstance(x,np.generic):return clean(x.item())
        if isinstance(x,float) and not np.isfinite(x):return None
        return x
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(clean(data),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temp.replace(path)


def log(*args):
    print(time.strftime('%H:%M:%S'),*args,flush=True)


def prepare(input_root):
    from demoparser2 import DemoParser
    OUT.mkdir(exist_ok=True,parents=True)
    ss=selections(input_root)
    for s in ss:
        if s['id'] in ['V1','V2']:
            f=input_root/'data/optical-flow-benchmark-v2/renders'/s['id']/'manifest.json'
        elif s['id'] in ['V3','V4']:
            f=next((input_root/'data/grant-comparison/full/match-live').glob('*'+s['demo_sha256'][:12]+'*720p60/manifest.json'))
        else:
            f=Path(s['manifest'])
        m=json.loads(f.read_text(encoding='utf-8'))
        p=next(x for x in m['players'] if x['steamid']==s['steamid'])
        c=next(x for x in p['chunks'] if x['start_tick']==s['chunk']['start_tick'])
        if s['id']=='V5':
            v=c['legacy_60fps']['video'];n=c['legacy_60fps']['validation']['decoded_frames'];first=0
        else:
            assert m['output_fps']==60
            v=c['video'];first=0;n=c['validation']['decoded_frames']
            if not Path(v).exists():v=p['output'];first=c['output_start_frame']
        assert Path(v).exists(),v
        s.update(master_video=v,master_manifest=str(f),master_first_frame=first,master_frames=n,
                 master_native_fps=64,master_fps=60,master_start_tick=c['start_tick'],master_end_tick=c['end_tick'])
        spec={k:s[k] for k in ['master_video','master_first_frame','master_frames','master_start_tick','demo_sha256']}
        s['key']=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:12]
        arraypath=OUT/(s['id']+'-'+s['key']+'-frames.npy')
        done=arraypath.with_suffix('.complete.json')
        if not done.exists():
            log('Decode real 60 FPS master',s['id'],n)
            cap=cv2.VideoCapture(v);assert cap.isOpened()
            assert abs(cap.get(cv2.CAP_PROP_FPS)-60)<.001
            cap.set(cv2.CAP_PROP_POS_FRAMES,first)
            frames=np.lib.format.open_memmap(arraypath,mode='w+',dtype=np.uint8,shape=(n,720,1280,3))
            for i in range(n):
                ok,bgr=cap.read();assert ok,(s['id'],i,n)
                assert bgr.shape==(720,1280,3)
                frames[i]=bgr
            frames.flush();del frames;cap.release()
            save(done,dict(source=v,source_start_frame=first,frames=n,source_sha256=sha(v)))
        s['array']=str(arraypath)
        raw=OUT/(s['id']+'-'+s['key']+'-raw.parquet')
        if not raw.exists():
            assert sha(s['demo'])==s['demo_sha256']
            parser=DemoParser(s['demo'])
            ticks=list(range(max(0,s['master_start_tick']-70),s['master_end_tick']+70))
            df=parser.parse_ticks(['yaw','pitch','X','Y','Z','is_alive','is_scoped','fov','shots_fired','aim_punch_angle','active_weapon_name'],ticks=ticks)
            df=df[df.steamid.astype(str).eq(s['steamid'])].sort_values('tick').drop_duplicates('tick')
            assert df.tick.min()<=s['master_start_tick'] and df.tick.max()>=s['master_end_tick']-2
            df.to_parquet(raw,index=False)
            events=parser.parse_event('weapon_fire')
            events=events[events.user_steamid.astype(str).eq(s['steamid']) & events.tick.between(ticks[0],ticks[-1])]
            events.to_csv(OUT/(s['id']+'-shots.csv'),index=False)
        s['raw']=str(raw)
        log('Prepared',s['id'],n/60,'seconds')
    save(OUT/'selection.json',ss)


def mask_and_K(width):
    scale=width/640;h=int(width*9/16)
    mask=np.zeros((360,640),np.uint8)
    mask[60:234,12:628]=255;mask[:115,:170]=0;mask[:105,465:]=0
    mask[180:,330:]=0;mask[165:195,305:335]=0
    mask=cv2.resize(mask,(width,h),interpolation=cv2.INTER_NEAREST)
    K=np.array([[width*.375,0,width/2],[0,width*.375,h/2],[0,0,1.]])
    return mask,K,scale


def fit_motion(p,q,K,scale):
    Rs=np.repeat(np.eye(3)[None],2,axis=0)
    if len(p)<20:return Rs,False,False,0,0.
    H,hi=cv2.findHomography(p,q,cv2.RANSAC,2*scale,maxIters=500,confidence=.995)
    if H is None or hi.sum()<16:return Rs,False,False,0,0.
    keep=hi.ravel().astype(bool)
    a=np.c_[p[keep],np.ones(keep.sum())]@np.linalg.inv(K).T
    b=np.c_[q[keep],np.ones(keep.sum())]@np.linalg.inv(K).T
    a/=np.linalg.norm(a,axis=1)[:,None];b/=np.linalg.norm(b,axis=1)[:,None]
    weights=np.ones(len(a))
    for _ in range(5):
        R=polar((b*weights[:,None]).T@a)
        residual=np.linalg.norm(a@R.T-b,axis=1)
        weights=np.minimum(1,max(.001,np.median(residual)*1.5)/np.maximum(residual,1e-8))
    Rs[:]=R
    # Essential-matrix pose is only used when cheirality and spatial support permit it.
    used=False
    if len(p)>=35:
        try:
            E,ei=cv2.findEssentialMat(p,q,K,method=cv2.RANSAC,prob=.999,threshold=scale,maxIters=500)
        except cv2.error:
            E,ei=None,None  # Static/pure-rotation correspondences can be degenerate.
        if E is not None and E.shape==(3,3) and ei.sum()>=30:
            try:
                n,Re,te,em=cv2.recoverPose(E,p,q,K,mask=ei.copy())
                parallax=np.median(np.linalg.norm((np.c_[p,np.ones(len(p))]@np.linalg.inv(K).T)@Re.T-
                                                  np.c_[q,np.ones(len(q))]@np.linalg.inv(K).T,axis=1))
                if n>=max(25,.65*int(ei.sum())) and parallax>.0015 and np.linalg.norm(Rotation.from_matrix(Re).as_rotvec())<.7:
                    Rs[1]=Re;used=True
            except cv2.error:
                pass
    return Rs,True,used,int(keep.sum()),float(np.median(residual)*K[0,0])


def track_lk(a,b,mask,scale):
    g0=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY);g1=cv2.cvtColor(b,cv2.COLOR_BGR2GRAY)
    p=cv2.goodFeaturesToTrack(g0,800,.01,8*scale,mask=mask)
    if p is None:return np.empty((0,2)),np.empty((0,2))
    win=int(25*scale)//2*2+1
    args=dict(winSize=(win,win),maxLevel=4,criteria=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,25,.01))
    q,st,_=cv2.calcOpticalFlowPyrLK(g0,g1,p,None,**args)
    back,sb,_=cv2.calcOpticalFlowPyrLK(g1,g0,q,None,**args)
    keep=(st.ravel()>0)&(sb.ravel()>0)&(np.linalg.norm(back-p,axis=2).ravel()<scale)
    return p.reshape(-1,2)[keep],q.reshape(-1,2)[keep]


class Raft:
    def __init__(self):
        import torch
        from torchvision.models.optical_flow import raft_small,Raft_Small_Weights
        self.torch=torch
        assert torch.cuda.is_available(),'RAFT study requires GPU'
        torch.set_num_threads(4)
        torch.backends.cudnn.benchmark=True
        self.model=raft_small(weights=Raft_Small_Weights.DEFAULT).cuda().eval()

    def batch(self,pairs):
        torch=self.torch
        a=torch.from_numpy(np.stack([x[0][...,::-1].copy() for x in pairs])).permute(0,3,1,2).cuda().float()/127.5-1
        b=torch.from_numpy(np.stack([x[1][...,::-1].copy() for x in pairs])).permute(0,3,1,2).cuda().float()/127.5-1
        with torch.inference_mode():
            flows=self.model(a,b,num_flow_updates=12)[-1]
        return flows.permute(0,2,3,1).cpu().numpy()


def raft_points(a,b,flow,mask,scale):
    p=cv2.goodFeaturesToTrack(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),800,.01,8*scale,mask=mask)
    if p is None:return np.empty((0,2)),np.empty((0,2))
    p=p.reshape(-1,2);xy=np.rint(p).astype(int);q=p+flow[xy[:,1],xy[:,0]]
    return p,q


def extract(engine):
    ss=json.loads((OUT/'selection.json').read_text(encoding='utf-8'))
    raft=Raft() if engine=='raft' else None
    for s in ss:
        master=np.load(s['array'],mmap_mode='r')
        for width,fps in [(640,60),(1280,60),(640,30),(1280,30)]:
            name=f"{s['id']}-{width}-{fps}-{engine}"
            output=OUT/(name+'.npz')
            if output.exists():
                cached=np.load(output)
                if str(cached['key'])==s['key'] and int(cached['algorithm_version'])==ALGORITHM_VERSION:
                    log('Cached',name);continue
            cv2.setRNGSeed(20261201)
            idx=np.arange(len(master)) if fps==60 else np.arange(1,len(master),2)
            mask,K,scale=mask_and_K(width)
            count=len(idx)-1
            matrices=np.repeat(np.eye(3)[None,None],count*2,axis=0).reshape(count,2,3,3)
            valid=np.zeros(count,bool);essential=np.zeros(count,bool);quality=np.zeros((count,4))
            start=time.perf_counter()
            def frame(index):
                x=np.asarray(master[idx[index]])
                return x if width==1280 else cv2.resize(x,(width,width*9//16),interpolation=cv2.INTER_AREA)
            step=2 if raft else 1
            for first in range(0,count,step):
                pairs=[(frame(i),frame(i+1)) for i in range(first,min(first+step,count))]
                flows=raft.batch(pairs) if raft else [None]*len(pairs)
                for j,((a,b),flow) in enumerate(zip(pairs,flows)):
                    i=first+j
                    p,q=raft_points(a,b,flow,mask,scale) if raft else track_lk(a,b,mask,scale)
                    keep=(q[:,0]>5*scale)&(q[:,0]<width-5*scale)&(q[:,1]>5*scale)&(q[:,1]<width*9/16-5*scale)
                    p,q=p[keep],q[keep]
                    R,ok,used,ni,resid=fit_motion(p,q,K,scale)
                    matrices[i]=R;valid[i]=ok;essential[i]=used
                    small0=cv2.cvtColor(cv2.resize(a,(160,90)),cv2.COLOR_BGR2GRAY)
                    small1=cv2.cvtColor(cv2.resize(b,(160,90)),cv2.COLOR_BGR2GRAY)
                    difference=float(np.mean(abs(small0.astype(float)-small1.astype(float))))
                    quality[i]=[len(p),ni,resid,difference]
                if first%240==0:
                    elapsed=time.perf_counter()-start
                    save(OUT/(engine+'-progress.json'),dict(variant=name,completed_pairs=first+len(pairs),pairs=count,elapsed_seconds=elapsed))
                    log(name,f'{first+len(pairs)}/{count}',f'{elapsed:.1f}s')
            elapsed=time.perf_counter()-start
            np.savez_compressed(output,matrices=matrices,valid=valid,essential=essential,quality=quality,
                                indices=idx,key=np.array(s['key']),algorithm_version=np.array(ALGORITHM_VERSION),elapsed=np.array(elapsed))
            log('Complete',name,f'{elapsed:.1f}s',f'valid {valid.mean():.3f}',f'essential {essential.mean():.3f}')
        del master
    save(OUT/(engine+'-progress.json'),dict(status='complete'))


def interp(df,ticks,cols):
    result=[]
    for c in cols:
        a=df[c].to_numpy(dtype=float)
        if c=='yaw':a=np.rad2deg(np.unwrap(np.deg2rad(a)))
        result.append(np.interp(ticks,df.tick,a))
    return np.column_stack(result)


def camera_stack(yawpitch):
    y,p=np.deg2rad(yawpitch).T
    C=np.empty((len(y),3,3))
    C[:,0]=np.c_[np.sin(y),-np.cos(y),np.zeros(len(y))]
    C[:,1]=np.c_[-np.sin(p)*np.cos(y),-np.sin(p)*np.sin(y),-np.cos(p)]
    C[:,2]=np.c_[np.cos(p)*np.cos(y),np.cos(p)*np.sin(y),-np.sin(p)]
    return C


def motion_truth(df,ticks):
    yp=interp(df,ticks,['yaw','pitch'])
    C=camera_stack(yp)
    R=C[1:]@C[:-1].transpose(0,2,1)
    local=np.rad2deg(Rotation.from_matrix(R).as_rotvec())[:,[1,0,2]]
    return yp,local


def native_indices(master_indices):
    # FFmpeg fps=60 from 64 FPS: exact half ties select the earlier source frame.
    # Verified against a lossless synthetic video carrying the frame index in every pixel.
    return ((2*np.asarray(master_indices)+1)*64-1)//120


def stats(pred,truth):
    if len(pred)==0:return dict(n=0)
    good=np.isfinite(pred).all(axis=1)&np.isfinite(truth).all(axis=1)
    p,t=pred[good],truth[good]
    if not len(p):return dict(n=0)
    err=p-t
    from scipy.stats import spearmanr
    return dict(n=len(p),mae=np.mean(abs(err),axis=0),rmse=np.sqrt(np.mean(err**2,axis=0)),
                p95=np.percentile(abs(err),95,axis=0),
                normalized_rmse=[float(np.sqrt(np.mean(err[:,j]**2))/np.std(t[:,j])) if np.std(t[:,j])>1e-9 else None for j in range(p.shape[1])],
                spearman=[float(spearmanr(p[:,j],t[:,j]).statistic) if min(np.std(p[:,j]),np.std(t[:,j]))>1e-9 else None for j in range(p.shape[1])],
                corr=[float(np.corrcoef(p[:,j],t[:,j])[0,1]) if min(np.std(p[:,j]),np.std(t[:,j]))>1e-9 else None for j in range(p.shape[1])],
                zero_mae=np.mean(abs(t),axis=0))


def features(local,fps):
    # Camera-axis angular velocity and its changes: no absolute heading or DEM anchor.
    vel=local*fps
    accel=np.diff(vel,axis=0)*fps
    jerk=np.diff(accel,axis=0)*fps
    speed=np.linalg.norm(vel[:,:2],axis=1)
    # Derivatives on a shared 100 ms grid, rather than a different frame interval at each FPS.
    cumulative=np.vstack([np.zeros((1,local.shape[1])),np.cumsum(local,axis=0)])
    times=np.arange(len(cumulative))/fps
    grid=np.arange(11)/10
    path100=np.column_stack([np.interp(grid,times,cumulative[:,j]) for j in range(local.shape[1])])
    v100=np.diff(path100,axis=0)*10
    a100=np.diff(v100,axis=0)*10
    j100=np.diff(a100,axis=0)*10
    def direction_rate(v,rate):
        angle=np.rad2deg(np.arctan2(v[:,1],v[:,0]))
        turn=(np.diff(angle)+180)%360-180
        moving=np.linalg.norm(v[:,:2],axis=1)>5
        values=abs(turn[moving[:-1]&moving[1:]])*rate
        return float(np.percentile(values,95)) if len(values) else np.nan
    return dict(speed_peak_100ms=float(np.max(np.linalg.norm(v100[:,:2],axis=1))),
                acceleration_peak_100ms=float(np.max(np.linalg.norm(a100[:,:2],axis=1))),
                jerk_rms_100ms=float(np.sqrt(np.mean(j100[:,:2]**2))),
                rotation_path=float(np.linalg.norm(local,axis=1).sum()),
                rotation_speed_mean=float(np.linalg.norm(vel,axis=1).mean()),
                rotation_speed_peak=float(np.linalg.norm(vel,axis=1).max()),
                rotation_speed_peak_100ms=float(np.linalg.norm(v100,axis=1).max()),
                direction_turn_p95=direction_rate(vel,fps),direction_turn_p95_100ms=direction_rate(v100,10),
                yaw_path=float(local[:,0].sum()),pitch_path=float(local[:,1].sum()),
                angular_path=float(np.linalg.norm(local[:,:2],axis=1).sum()),
                speed_mean=float(speed.mean()),speed_p95=float(np.percentile(speed,95)),speed_peak=float(speed.max()),
                acceleration_rms=float(np.sqrt(np.mean(accel[:,:2]**2))),
                acceleration_peak=float(np.max(np.linalg.norm(accel[:,:2],axis=1))),
                jerk_rms=float(np.sqrt(np.mean(jerk[:,:2]**2))),
                peak_time=float(np.argmax(speed)/fps),stop_fraction=float(np.mean(speed<5.)))


def sampling_loss(ss):
    rows=[]
    for s in ss:
        df=pd.read_parquet(s['raw'])
        # Exact regular 64 Hz grid as a reference; 30/60 are mathematical sampling only.
        start=s['master_start_tick'];end=s['master_end_tick']
        for second in range(int((end-start)/64)-1):
            t=start+second*64
            _,ref=motion_truth(df,t+np.arange(65))
            # Report discontinuities, but keep the main continuous-window comparison separate.
            jump=bool(np.max(np.linalg.norm(ref,axis=1))>30)
            fref=features(ref,64)
            for fps in [30,60]:
                _,sample=motion_truth(df,t+np.arange(fps+1)*64/fps)
                fs=features(sample,fps)
                rows.append(dict(id=s['id'],second=second,fps=fps,discontinuity=jump,
                                 **{k+'_reference':v for k,v in fref.items()},**fs))
    df=pd.DataFrame(rows);df.to_csv(OUT/'fps-sampling-features.csv',index=False)
    results=[]
    for fps,d in df[~df.discontinuity].groupby('fps'):
        measures={}
        for key in ['yaw_path','pitch_path','angular_path','speed_peak','acceleration_peak','jerk_rms','peak_time',
                    'speed_peak_100ms','acceleration_peak_100ms','jerk_rms_100ms','rotation_path','rotation_speed_peak_100ms',
                    'direction_turn_p95','direction_turn_p95_100ms']:
            p=d[key].to_numpy();t=d[key+'_reference'].to_numpy()
            good=np.isfinite(p)&np.isfinite(t);p,t=p[good],t[good]
            measures[key]=dict(mae=float(np.mean(abs(p-t))),median_ratio=float(np.median(p[abs(t)>1e-8]/t[abs(t)>1e-8])) if np.any(abs(t)>1e-8) else None)
        results.append(dict(fps=int(fps),windows=len(d),features=measures))
    save(OUT/'fps-sampling-results.json',results)


def evaluate():
    ss=json.loads((OUT/'selection.json').read_text(encoding='utf-8'))
    sampling_loss(ss)
    results=[];feature_rows=[];event_rows=[];groups={};calibrations=[]
    for s in ss:
        raw=pd.read_parquet(s['raw'])
        raw_ticks=np.arange(s['master_start_tick']-5,s['master_end_tick']+5)
        _,raw_motion=motion_truth(raw,raw_ticks)
        jump_ticks=raw_ticks[1:][np.linalg.norm(raw_motion,axis=1)>30]
        # Calibrate once per master using 640px/60FPS LK; same offset for all algorithms and variants.
        ref=np.load(OUT/f"{s['id']}-640-60-lk.npz")
        n=len(ref['indices']);cut=min(int(.3*n),600)
        nominal=s['master_start_tick']+native_indices(ref['indices'])
        proxy=np.rad2deg(Rotation.from_matrix(ref['matrices'][:,0]).as_rotvec())[:,[1,0,2]]
        scores=[]
        for off in np.arange(-32,32.01,.5):
            _,truth=motion_truth(raw,nominal+off)
            ok=ref['valid'][:cut-1]
            scores.append((float(np.mean((proxy[:cut-1][ok,:2]-truth[:cut-1][ok,:2])**2)),float(off)))
        _,offset=min(scores)
        _,initial_truth=motion_truth(raw,nominal)
        timing_identifiable=bool(np.max(np.std(initial_truth[:cut-1,:2],axis=0))>.02)
        if not timing_identifiable:
            offset=0.  # No motion means timing cannot be identified; preserve nominal metadata.
        calibration=dict(id=s['id'],offset_ticks=offset,calibration_seconds=cut/60,boundary=abs(offset)>=32,
                         timing_identifiable=timing_identifiable,
                         alignment='scheduled native ticks + exact discrete frame selection + initial DEM calibration; no independent per-frame engine tick telemetry')
        calibrations.append(calibration)
        shots=pd.read_csv(OUT/(s['id']+'-shots.csv'))
        for width,fps in [(640,60),(1280,60),(640,30),(1280,30)]:
            idx=np.arange(s['master_frames']) if fps==60 else np.arange(1,s['master_frames'],2)
            ticks=s['master_start_tick']+native_indices(idx)+offset
            yp,truth=motion_truth(raw,ticks)
            xyz=interp(raw,ticks,['X','Y','Z'])
            linear=np.linalg.norm(np.diff(xyz,axis=0),axis=1)*fps
            # DEM-only masks stratify the evaluation; they are never passed to extract().
            speed=np.linalg.norm(truth[:,:2],axis=1)*fps
            # Use identical 64 Hz reference discontinuities for every FPS/resolution variant.
            # Otherwise a real fast move could be excluded at 30 FPS but retained at 60 FPS.
            nearcut=np.array([bool(np.any(abs(jump_ticks-t)<=6.4)) for t in ticks[1:]])
            hold=idx[1:]>=cut
            shooting=np.array([bool(np.any(abs(shots.tick.to_numpy()-t)<=6.4)) for t in ticks[1:]])
            labels=dict(all=hold,continuous=hold&~nearcut,stationary=hold&~nearcut&(linear<5),
                        walking=hold&~nearcut&(linear>50),micro=hold&~nearcut&(speed>2)&(speed<30),
                        fast=hold&~nearcut&(speed>180),shooting=hold&~nearcut&shooting,
                        still=hold&~nearcut&(speed<2),discontinuities=hold&nearcut)
            for engine in ['lk','raft']:
                file=OUT/f"{s['id']}-{width}-{fps}-{engine}.npz"
                if not file.exists():continue
                data=np.load(file)
                assert str(data['key'])==s['key']
                assert np.array_equal(data['indices'],idx)
                confidence=(data['quality'][:,1]/np.maximum(data['quality'][:,0],1))*np.exp(-data['quality'][:,2]/(2*width/640))
                for mi,method in enumerate(METHODS):
                    pred=np.rad2deg(Rotation.from_matrix(data['matrices'][:,mi]).as_rotvec())[:,[1,0,2]]
                    row=dict(id=s['id'],width=width,fps=fps,engine=engine,method=method,elapsed_seconds=float(data['elapsed']),
                             processed_pairs=len(pred),
                             valid_fraction=float(data['valid'][hold].mean()),essential_fraction=float(data['essential'][hold].mean()),
                             metrics={name:stats(pred[mask,:2]*fps,truth[mask,:2]*fps) for name,mask in labels.items()},
                             delta_metrics=stats(pred[hold,:2],truth[hold,:2]),
                             global_velocity_metrics=stats(pred[labels['continuous'],:2]*fps,np.diff(yp,axis=0)[labels['continuous']]*fps))
                    results.append(row)
                    key=(width,fps,engine,method)
                    groups.setdefault(key,[]).append((pred,truth,labels,np.diff(yp,axis=0),confidence))
                    name=f"{s['id']}-{width}-{fps}-{engine}-{method}"
                    frame=pd.DataFrame(dict(seconds=idx[1:]/60,tick=ticks[1:],heldout=hold,continuous=~nearcut,
                                            valid=data['valid'],linear_speed=linear,shooting=shooting,
                                            tracked_points=data['quality'][:,0],inliers=data['quality'][:,1],
                                            residual_pixels=data['quality'][:,2],image_difference=data['quality'][:,3],
                                            essential_used=data['essential'],confidence=confidence,
                                            yaw_velocity=pred[:,0]*fps,pitch_velocity=pred[:,1]*fps,
                                            gt_yaw_velocity=truth[:,0]*fps,gt_pitch_velocity=truth[:,1]*fps,
                                            gt_global_yaw_velocity=np.diff(yp[:,0])*fps,gt_global_pitch_velocity=np.diff(yp[:,1])*fps,
                                            rotation_magnitude=np.linalg.norm(pred,axis=1)*fps))
                    frame.to_csv(OUT/(name+'-frames.csv'),index=False)
                    # Matched non-overlapping 1 s windows entirely outside calibration and cuts.
                    for second in range(int(np.ceil(cut/60)),int(len(idx)/fps)-1):
                        select=(idx[1:]/60>=second)&(idx[1:]/60<second+1)
                        if select.sum()!=fps or nearcut[select].any():continue
                        fp=features(pred[select],fps);ft=features(truth[select],fps)
                        feature_rows.append(dict(id=s['id'],width=width,fps=fps,engine=engine,method=method,second=second,
                                                 match_sha256=s['demo_sha256'],player_steamid=s['steamid'],
                                                 valid_fraction=float(data['valid'][select].mean()),confidence_mean=float(confidence[select].mean()),
                                                 **fp,**{k+'_reference':v for k,v in ft.items()}))
                    # Peaks label fast movement, never cheating; compare amplitude and temporal localisation.
                    from scipy.signal import find_peaks
                    peaks,_=find_peaks(speed,height=180,distance=max(1,int(fps*.2)),prominence=60)
                    predspeed=np.linalg.norm(pred[:,:2],axis=1)*fps
                    predicted_peaks,_=find_peaks(predspeed,height=180,distance=max(1,int(fps*.2)),prominence=60)
                    gt_events=[int(i) for i in peaks if hold[i] and not nearcut[i]]
                    predicted_events=[int(i) for i in predicted_peaks if hold[i] and not nearcut[i]]
                    detection=[]
                    for tolerance in [.02,.05,.1]:
                        remaining=set(predicted_events);errors=[]
                        for peak in gt_events:
                            candidates=[i for i in remaining if abs(i-peak)/fps<=tolerance+1e-8]
                            if candidates:
                                best=min(candidates,key=lambda i:abs(i-peak));remaining.remove(best);errors.append((best-peak)/fps*1000)
                        tp=len(errors);fp=len(predicted_events)-tp;fn=len(gt_events)-tp
                        detection.append(dict(tolerance_ms=tolerance*1000,tp=tp,fp=fp,fn=fn,
                                              precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,
                                              median_absolute_timing_ms=float(np.median(np.abs(errors))) if errors else None))
                    row['fast_motion_detection']=detection
                    for peak in peaks:
                        if not hold[peak] or nearcut[peak]:continue
                        left=max(0,peak-int(fps*.1));right=min(len(pred),peak+int(fps*.1)+1)
                        best=left+int(np.argmax(predspeed[left:right]))
                        event_rows.append(dict(id=s['id'],width=width,fps=fps,engine=engine,method=method,
                                               gt_peak_time=float(idx[peak+1]/60),gt_peak_speed=float(speed[peak]),
                                               predicted_peak_speed=float(predspeed[best]),timing_error_ms=(best-peak)/fps*1000,
                                               peak_ratio=float(predspeed[best]/speed[peak])))
        log('Evaluated',s['id'],'offset',offset)
    aggregates=[]
    for (width,fps,engine,method),items in groups.items():
        strata={}
        for label in items[0][2]:
            p=np.concatenate([x[0][x[2][label],:2] for x in items])*fps
            t=np.concatenate([x[1][x[2][label],:2] for x in items])*fps
            strata[label]=stats(p,t)
        gp=np.concatenate([x[0][x[2]['continuous'],:2] for x in items])*fps
        gt=np.concatenate([x[3][x[2]['continuous']] for x in items])*fps
        qt=np.concatenate([x[4][x[2]['continuous']] for x in items])
        fastmask=np.concatenate([x[2]['fast'][x[2]['continuous']] for x in items])
        quality_curve=[]
        tp=np.concatenate([x[1][x[2]['continuous'],:2] for x in items])*fps
        for threshold in [0,.2,.4,.6,.8]:
            keep=qt>=threshold
            quality_curve.append(dict(threshold=threshold,coverage=float(keep.mean()),
                                      fast_motion_coverage=float(keep[fastmask].mean()) if fastmask.any() else None,
                                      metrics=stats(gp[keep],tp[keep])))
        aggregates.append(dict(width=width,fps=fps,engine=engine,method=method,clips=len(items),metrics=strata,global_velocity_metrics=stats(gp,gt),quality_curve=quality_curve))
        detection=[]
        matched_results=[r for r in results if (r['width'],r['fps'],r['engine'],r['method'])==(width,fps,engine,method)]
        for i,tolerance in enumerate([20,50,100]):
            tp=sum(r['fast_motion_detection'][i]['tp'] for r in matched_results)
            fp=sum(r['fast_motion_detection'][i]['fp'] for r in matched_results)
            fn=sum(r['fast_motion_detection'][i]['fn'] for r in matched_results)
            detection.append(dict(tolerance_ms=tolerance,tp=tp,fp=fp,fn=fn,
                                  precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None))
        aggregates[-1]['fast_motion_detection']=detection
    fr=pd.DataFrame(feature_rows);fr.to_csv(OUT/'window-features.csv',index=False)
    pd.DataFrame(event_rows).to_csv(OUT/'fast-motion-events.csv',index=False)
    fsummary=[]
    if len(fr):
        for key,d in fr.groupby(['width','fps','engine','method']):
            fs={}
            perclip={}
            for feature in ['yaw_path','pitch_path','angular_path','speed_mean','speed_peak','acceleration_rms','acceleration_peak','jerk_rms','peak_time','stop_fraction',
                            'speed_peak_100ms','acceleration_peak_100ms','jerk_rms_100ms',
                            'rotation_path','rotation_speed_mean','rotation_speed_peak','rotation_speed_peak_100ms',
                            'direction_turn_p95','direction_turn_p95_100ms']:
                fs[feature]=stats(d[[feature]].to_numpy(),d[[feature+'_reference']].to_numpy())
                perclip[feature]={sid:stats(g[[feature]].to_numpy(),g[[feature+'_reference']].to_numpy()) for sid,g in d.groupby('id')}
            fsummary.append(dict(width=key[0],fps=key[1],engine=key[2],method=key[3],features=fs,per_clip=perclip))
    packages = ['numpy', 'opencv-python-headless', 'demoparser2', 'scipy']
    for optional in ['torch', 'torchvision']:
        try:
            importlib.metadata.distribution(optional)
        except importlib.metadata.PackageNotFoundError:
            continue
        packages.append(optional)
    save(OUT/'results.json',dict(complete=len(results)==80,expected_results=80,completed_results=len(results),algorithm_version=ALGORITHM_VERSION,results=results,aggregate=aggregates,
                               features=fsummary,calibrations=calibrations,detector_test='not_applicable_no_detector_or_confirmed_aimbot_labels',
                               versions={p:importlib.metadata.version(p) for p in packages}))
    save(OUT/'feature-schema.json',dict(
        inference_input='video frames + known FOV; no DEM or initial yaw/pitch',
        angular_units='degrees; velocities degrees/s, accelerations degrees/s^2, jerk degrees/s^3',
        candidate_features=list(features(np.zeros((60,3)),60)),
        quality_features=['valid_fraction','confidence_mean'],
        grouping_fields=['match_sha256','player_steamid','id','second'],
        evaluation_only='All *_reference columns, gt_* frame columns, linear_speed and shooting are DEM-derived and must not enter a video-only model.',
        aim_labels='not available; fast motion is not an aimbot label',
        future_split='Group by match and preferably also by player before preprocessing/training; all FPS/resolution variants of one match must stay together.'))
    paired=[];rng=np.random.default_rng(20261201)
    lookup={(r['id'],r['width'],r['fps'],r['engine'],r['method']):r for r in results}
    contrasts=[]
    for engine in ['lk','raft']:
        for fps in [30,60]:
            contrasts.append(('1280_minus_640',(1280,fps,engine,'rotation'),(640,fps,engine,'rotation')))
        for width in [640,1280]:
            contrasts.append(('60fps_minus_30fps',(width,60,engine,'rotation'),(width,30,engine,'rotation')))
    for width in [640,1280]:
        for fps in [30,60]:
            contrasts.append(('raft_minus_lk',(width,fps,'raft','rotation'),(width,fps,'lk','rotation')))
    for name,left,right in contrasts:
        ids=[s['id'] for s in ss if (s['id'],*left) in lookup and (s['id'],*right) in lookup]
        if len(ids)!=5:continue
        diffs=np.array([np.array(lookup[(sid,*left)]['metrics']['continuous']['mae'])-
                        np.array(lookup[(sid,*right)]['metrics']['continuous']['mae']) for sid in ids])
        boot=diffs[rng.integers(0,5,(10000,5))].mean(axis=1)
        paired.append(dict(comparison=name,left=left,right=right,independent_matches=5,
                           mean_difference_deg_per_s=diffs.mean(axis=0),bootstrap95=np.percentile(boot,[2.5,97.5],axis=0),
                           interpretation='Positive means larger error for the left variant. Bootstrap resamples matches, not frames; exploratory with only five matches.'))
    save(OUT/'paired-comparisons.json',paired)
    report(ss,aggregates,fsummary,calibrations)


def report(ss,agg,fs,cal):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    def pair(values):return ' / '.join(f'{v:.2f}' for v in values)
    rows=[]
    for a in sorted(agg,key=lambda a:(a['engine'],a['method'],a['fps'],a['width'])):
        m=a['metrics']['continuous']
        rows.append(f"<tr><td>{a['engine']} / {a['method']}</td><td>{a['width']} px / {a['fps']} FPS</td><td>{a['clips']}</td>"
                    f"<td>{m['n']}</td><td>{pair(m['mae'])}</td><td>{pair(m['p95'])}</td><td>{pair(m['zero_mae'])}</td></tr>")
    sampling=json.loads((OUT/'fps-sampling-results.json').read_text())
    srows=[]
    for s in sampling:
        fsamp=s['features']
        srows.append(f"<tr><td>{s['fps']}</td><td>{s['windows']}</td><td>{fsamp['speed_peak']['median_ratio']:.3f}</td>"
                     f"<td>{fsamp['acceleration_peak']['median_ratio']:.3f}</td><td>{fsamp['jerk_rms']['median_ratio']:.3f}</td></tr>")
    smoothrows=[]
    for s in sampling:
        z=s['features']
        smoothrows.append(f"<tr><td>{s['fps']}</td><td>{z['speed_peak_100ms']['median_ratio']:.3f}</td>"
                          f"<td>{z['acceleration_peak_100ms']['median_ratio']:.3f}</td><td>{z['jerk_rms_100ms']['median_ratio']:.3f}</td></tr>")
    frows=[]
    for f in fs:
        x=f['features']
        vals=[x[k]['corr'][0] for k in ['angular_path','speed_peak','acceleration_peak','jerk_rms']]
        frows.append(f"<tr><td>{f['engine']} / {f['method']}</td><td>{f['width']} / {f['fps']}</td>"+''.join(f'<td>{v:.3f}</td>' if v is not None else '<td>—</td>' for v in vals)+'</tr>')
    robustrows=[]
    for f in fs:
        z=f['features'];keys=['rotation_path','rotation_speed_peak_100ms','acceleration_peak_100ms','jerk_rms_100ms']
        vals=[z[k]['corr'][0] for k in keys]
        robustrows.append(f"<tr><td>{f['engine']} / {f['method']}</td><td>{f['width']} / {f['fps']}</td>"+
                          ''.join(f'<td>{v:.3f}</td>' if v is not None else '<td>—</td>' for v in vals)+'</tr>')
    globalrows=[]
    for a in agg:
        globalrows.append(f"<tr><td>{a['engine']} / {a['method']}</td><td>{a['width']} / {a['fps']}</td>"
                          f"<td>{pair(a['global_velocity_metrics']['mae'])}</td><td>{pair(a['global_velocity_metrics']['corr'])}</td></tr>")
    erows=[]
    for a in agg:
        z=a['fast_motion_detection'][1]
        precision='—' if z['precision'] is None else f"{z['precision']:.3f}"
        recall='—' if z['recall'] is None else f"{z['recall']:.3f}"
        erows.append(f"<tr><td>{a['engine']} / {a['method']}</td><td>{a['width']} / {a['fps']}</td>"
                     f"<td>{z['tp']} / {z['fp']} / {z['fn']}</td><td>{precision}</td><td>{recall}</td></tr>")
    source_rows=[]
    for s,c in zip(ss,cal):
        source_rows.append(f"<tr><td>{s['id']}</td><td>{s['demo_sha256'][:12]}</td><td>{s['master_start_tick']}–{s['master_end_tick']}</td>"
                           f"<td>{s['master_frames']/60:.3f} s</td><td>{c['offset_ticks']:+g}</td></tr>")
    conclusion=''
    if len(agg)==16 and all(a['clips']==5 for a in agg):
        summaryrows=[]
        for engine in ['lk','raft']:
            for width,fps in [(640,60),(1280,60),(640,30),(1280,30)]:
                f=next(f for f in fs if (f['engine'],f['method'],f['width'],f['fps'])==(engine,'rotation',width,fps))
                a=next(a for a in agg if (a['engine'],a['method'],a['width'],a['fps'])==(engine,'rotation',width,fps))
                z=f['features']
                summaryrows.append(f"<tr><td>{engine}</td><td>{width} / {fps}</td><td>{z['rotation_speed_peak_100ms']['corr'][0]:.3f}</td>"
                                   f"<td>{z['acceleration_peak_100ms']['corr'][0]:.3f}</td><td>{z['direction_turn_p95_100ms']['corr'][0]:.3f}</td>"
                                   f"<td>{pair(a['metrics']['continuous']['mae'])}</td></tr>")
        conclusion='''<h2>Wniosek do wyboru cech i modelu</h2>
<p><b>Z obrazu da się odzyskać użyteczne sygnały ruchu, ale nie są one wierną kopią telemetrii DEM.</b> Do dalszych badań proponujemy prędkości lokalnego obrotu z trzema osiami, pełną prędkość kątową, drogę obrotu, cechy w skali 100 ms i maskę jakości pomiaru. Zmiany kierunku są mniej stabilne i powinny trafić do osobnego testu usuwania/dodawania cech.</p>
<p>Praktyczny punkt startowy to <b>materiał 60 FPS i ekstrakcja 640×360</b>, z LK jako tańszym punktem odniesienia i RAFT jako porównaniem. Nie wybieramy architektury detektora na podstawie samej korelacji: bez potwierdzonych etykiet nie można rozstrzygnąć, które cechy odróżniają aimbota. Przyszły model należy trenować i oceniać także na cechach rzeczywiście odzyskanych z obrazu.</p>
<p>Poniżej skrót dla geometrii rotation. Korelacje dotyczą cech w oknach 1 s; ostatnia kolumna to błędy prędkości yaw / pitch w lokalnych osiach. Dokładne błędy, nRMSE, Spearman i wyniki dla każdego meczu są w JSON.</p>
<table><tr><th>Algorytm</th><th>Szerokość / FPS</th><th>Korelacja szczytu prędkości 100 ms</th><th>Korelacja szczytu przyspieszenia 100 ms</th><th>Korelacja zmiany kierunku 100 ms</th><th>MAE lokalnej prędkości [°/s]</th></tr>SUMMARY</table>
<p>To pilot na pięciu klipach (około 178,5 s), nie osiemdziesiąt niezależnych filmów. Powstało 80 zestawów metryk: 5 filmów × 4 warianty × 2 algorytmy przepływu × 2 modele geometrii. Brak testu skuteczności detektora jest zgodny z aktualnym etapem projektu: model jeszcze nie istnieje.</p>'''.replace('SUMMARY',''.join(summaryrows))
        fig,(left,right)=plt.subplots(1,2,figsize=(13,5))
        keys=['rotation_path','rotation_speed_peak_100ms','acceleration_peak_100ms','jerk_rms_100ms','direction_turn_p95_100ms']
        labels=['Droga obrotu 3D','Szczyt prędkości 100 ms','Szczyt przyspieszenia 100 ms','Jerk RMS 100 ms','Zmiana kierunku 100 ms']
        yy=np.arange(len(keys))
        for i,engine in enumerate(['lk','raft']):
            f=next(f for f in fs if (f['engine'],f['method'],f['width'],f['fps'])==(engine,'rotation',640,60))
            vals=[f['features'][k]['corr'][0] for k in keys]
            left.barh(yy+(i-.5)*.32,vals,height=.3,label=engine)
        left.set_yticks(yy,labels);left.invert_yaxis();left.set_xlim(0,1.03);left.set_xlabel('Korelacja z DEM w oknach 1 s');left.set_title('Cechy z obrazu: 640×360 / 60 FPS');left.legend();left.grid(axis='x',alpha=.2)
        xx=np.arange(3)
        for i,fps in enumerate([30,60]):
            sample=next(s for s in sampling if s['fps']==fps)
            vals=[sample['features'][k]['median_ratio'] for k in ['speed_peak','acceleration_peak','jerk_rms']]
            right.bar(xx+(i-.5)*.32,vals,width=.3,label=f'{fps} FPS')
        right.set_xticks(xx,['Szczyt prędkości','Szczyt przysp.','Jerk RMS']);right.set_ylim(0,1.06);right.set_ylabel('Mediana ilorazu względem DEM 64 Hz');right.set_title('Samo próbkowanie: surowe pochodne');right.legend();right.grid(axis='y',alpha=.2)
        fig.tight_layout();fig.savefig(OUT/'feature-reliability.png',dpi=150);plt.close(fig)
        conclusion+='<img src="feature-reliability.png" alt="Zgodność cech z DEM oraz wpływ samego FPS">'
    fig,axes=plt.subplots(2,2,figsize=(12,8))
    for ax,stratum in zip(axes.ravel(),['continuous','micro','fast','walking']):
        for engine in ['lk','raft']:
            xs=[];ys=[]
            for width,fps in [(640,30),(1280,30),(640,60),(1280,60)]:
                a=next((a for a in agg if a['width']==width and a['fps']==fps and a['engine']==engine and a['method']=='rotation'),None)
                if a and a['metrics'][stratum]['n']:
                    xs.append(f'{width}/{fps}');ys.append(np.mean(a['metrics'][stratum]['mae']))
            ax.plot(xs,ys,marker='o',label=engine)
        ax.set_title(stratum);ax.set_ylabel('Mean yaw/pitch angular velocity MAE [deg/s]');ax.grid(alpha=.2);ax.legend()
    fig.tight_layout();fig.savefig(OUT/'variants.png',dpi=150);plt.close(fig)
    htmltext='''<!doctype html><html lang="pl"><meta charset="utf-8"><title>Cechy celowania z wideo — rozszerzony eksperyment</title>
<style>body{font:16px/1.6 system-ui,sans-serif;max-width:1300px;margin:40px auto;padding:0 24px;color:#182133;background:#f8fafc}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;background:white}td,th{border:1px solid #d5dce5;padding:8px}th{background:#e8eef5;text-align:left}h2{margin-top:36px}img{max-width:100%}.note{background:#e8f0fc;padding:18px;border-left:5px solid #3569aa}code{background:#e8eef5}li{margin:8px 0}</style>
<h1>Czy da się odzyskać cechy celowania z samego filmu?</h1><p>Rozszerzony eksperyment, 1 grudnia 2026. Te same pięć DEM co wcześniej. Cztery warianty na każdy film, dwa algorytmy przepływu i dwa modele geometrii.</p>
<p class="note"><b>Cel:</b> wybrać wiarygodne cechy i kierunek budowy przyszłego detektora. Nie istnieje jeszcze detektor ani potwierdzone etykiety aimbota dla tych fragmentów, więc ten raport nie zawiera skuteczności wykrywania cheatów.</p>
<h2>1. Utrata informacji przez sam FPS</h2><p>Surowe kąty DEM z próbkowaniem 64 Hz porównano z idealnym próbkowaniem 30/60 Hz przez interpolację. Bez optical flow, kompresji i błędu renderu. Współczynnik 1 oznacza zachowanie wartości cechy, 0,5 — połowę. Tabela pokazuje mediany ilorazów w ciągłych oknach 1 s; pominięto okna ze skokiem ponad 30° między tickami. Pochodne są surowymi różnicami skończonymi, bez wygładzania. To ograniczenie tej definicji cech, nie informacyjna granica każdego możliwego modelu.</p>
<table><tr><th>FPS</th><th>Okna</th><th>Szczyt prędkości</th><th>Szczyt przyspieszenia</th><th>RMS jerk</th></tr>SAMPLING</table>
<p>Ten sam test z pochodnymi na wspólnej siatce 100 ms daje poniższe ilorazy. Większa zgodność oznacza zachowanie ruchu w tej skali czasu; nie dowodzi zachowania detali krótszych niż 100 ms ani przydatności do rozróżniania aimbota.</p>
<table><tr><th>FPS</th><th>Szczyt prędkości 100 ms</th><th>Szczyt przyspieszenia 100 ms</th><th>Jerk RMS 100 ms</th></tr>SMOOTH</table>
<h2>2. Cztery warianty obrazu i estymatory</h2><p>W każdej komórce metryk: yaw / pitch w stopniach na sekundę. Oceniane są lokalne osie obrotu kamery, a nie bezwzględny kierunek świata. Dane DEM przeliczono do tych samych osi przez względną macierz obrotu. Metryki dotyczą części odłożonej do oceny, z wyłączeniem ±0,1 s od skoków >30° w jednym ticku DEM 64 Hz, identycznych we wszystkich wariantach. Wyniki obejmujące skoki oraz wszystkie stratyfikacje są w results.json.</p>
<table><tr><th>Algorytm / geometria</th><th>Wariant</th><th>Klipy</th><th>Pary</th><th>MAE prędkości [°/s]</th><th>P95 [°/s]</th><th>MAE zawsze zero [°/s]</th></tr>ROWS</table>
<img src="variants.png" alt="Porównanie wariantów dla mikroruchów, ruchów szybkich i chodzenia">
<h2>3. Zachowanie cech w oknach 1 s</h2><p>Korelacja Pearsona między cechami z obrazu i DEM. Okna po kalibracji, bez dużych skoków. Wysoka korelacja nie oznacza poprawnej skali ani skuteczności detekcji. Każde okno zachowuje identyfikator meczu, aby przyszły podział trening/test nie mieszał wariantów tej samej sceny.</p>
<table><tr><th>Algorytm / geometria</th><th>Szerokość / FPS</th><th>Długość drogi kątowej</th><th>Szczyt prędkości</th><th>Szczyt przyspieszenia</th><th>Jerk RMS</th></tr>FEATURES</table>
<p>Alternatywne cechy: pełna droga obrotu z trzech osi (niezależna od orientacji układu współrzędnych) oraz pochodne w skali 100 ms. Poniżej również korelacje; błędy skali są w results.json.</p>
<table><tr><th>Algorytm / geometria</th><th>Szerokość / FPS</th><th>Droga obrotu 3D</th><th>Szczyt prędkości 100 ms</th><th>Szczyt przyspieszenia 100 ms</th><th>Jerk RMS 100 ms</th></tr>ROBUST</table>
<h2>Zgodność z surowymi osiami yaw/pitch świata</h2><p>Lokalna oś kamery zależy od jej pochylenia. Poniżej dodatkowy, bardziej bezpośredni test: potraktowanie dwóch lokalnych składowych jako przybliżenia prędkości yaw/pitch w DEM, bez korekty początkowym kątem. Nie zastępuje on estymacji bezwzględnych kątów świata, ale pokazuje różnicę między proponowanymi cechami obrazu a oryginalną telemetrią.</p>
<table><tr><th>Algorytm / geometria</th><th>Szerokość / FPS</th><th>MAE [°/s], yaw / pitch</th><th>Korelacja, yaw / pitch</th></tr>GLOBAL</table>
<h2>Zachowanie szczytów szybkich ruchów</h2><p>To <b>detekcja ruchów, nie aimbota</b>. Piki prędkości &gt;180°/s z prominence &gt;60°/s i odstępem co najmniej 0,2 s. Tabela pokazuje dopasowanie jeden do jednego w tolerancji ±50 ms: TP / FP / FN, precision i recall. W JSON są też tolerancje ±20 i ±100 ms.</p>
<table><tr><th>Algorytm / geometria</th><th>Szerokość / FPS</th><th>TP / FP / FN</th><th>Precision</th><th>Recall</th></tr>EVENTS</table>
<h2>Źródła i kalibracja</h2><p>Każdy wiersz to inny DEM i inny gracz. Offset jest wspólny dla wszystkich wariantów danego filmu. Przy słabym ruchu początkowym zachowywany jest nominalny offset 0; pole timing_identifiable w JSON określa identyfikowalność. Granice klipów, klatki źródłowe i hashe są w selection.json.</p>
<table><tr><th>Film</th><th>SHA-256 DEM, skrót</th><th>Ticki</th><th>Materiał 60 FPS</th><th>Offset [ticki]</th></tr>SOURCES</table>
<h2>4. Warunki eksperymentu i ograniczenia</h2><ul>
<li>Wszystkie warianty każdego filmu pochodzą z jednego prawdziwego materiału 1280×720 / 60 FPS. Dla V1 i V2 ponownie uruchomiono natywny render tego samego fragmentu DEM z 64 FPS do 60 FPS. V3/V4 korzystają z wcześniejszych renderów 60 FPS, V5 z zachowanego pierwotnego klipu 60 FPS. Brak sztucznych klatek.</li>
<li>30 FPS powstaje przez jawny wybór klatek 1,3,5,… (indeksy od zera) z materiału 60 FPS. To świadomy wybór jednej fazy, nie domyślna faza filtra FFmpeg. 640×360 powstaje przez INTER_AREA. Każda wybrana klatka ma jawny indeks w masterze i nominalny tick źródłowy. Mapowanie natywnego renderu 64 → 60 FPS zweryfikowano na bezstratnym filmie z numerami klatek, włącznie z regułą zaokrąglania połówek. Offset ustalono raz na początku mastera przy LK 640/60, a następnie użyto identycznego dla wszystkich wariantów i obu algorytmów.</li>
<li><b>Synchronizacja nie jest niezależnie potwierdzonym odczytem ticka silnika dla każdej klatki.</b> Manifest wyznacza początek renderu, model wyboru klatek wyznacza dyskretny indeks ticka, a początek dopasowano do DEM. To lepsza kontrola porównawcza niż osobne dopasowanie każdej metody, ale pozostaje możliwy błąd fazy renderu/interpolacji.</li>
<li>Ekstrakcja korzysta wyłącznie z par obrazów i stałej macierzy projekcji. Nie dostaje DEM, yaw/pitch, etykiet ruchu ani początkowej orientacji. DEM służy wyłącznie do kalibracji osi czasu i oceny. Wyjściem jest lokalna prędkość obrotu kamery, w tym dwie osie zbliżone do yaw i pitch. Bez dodatkowego odniesienia nie jest to absolutny yaw/pitch świata ani fizyczny ruch myszy.</li>
<li>Przyjęto standardowe FOV: 90° przy proporcjach 4:3, tj. około 106,26° poziomo dla 16:9. Brak adaptacyjnej estymacji FOV i zoomu. Pola is_scoped/fov zapisano do kontroli zakresu. Ruch renderowanej kamery może zawierać odrzut i animacje, których nie utożsamiamy automatycznie z surowym kątem myszy.</li>
<li>LK śledzi do 800 narożników z kontrolą przód–tył. RAFT-Small używa oficjalnych wag Raft_Small_Weights.DEFAULT i 12 iteracji w FP32 na GPU, bez treningu na CS2. Dla RAFT narożniki są punktami odczytu gęstego przepływu, bez drugiego przebiegu wstecz. Maski HUD i broni są takie same geometrycznie w obu rozdzielczościach.</li>
<li>Rotation to odporne dopasowanie promieni kamery. Essential_hybrid próbuje oddzielić translację od obrotu przez macierz essential i kontrolę cheirality; przy braku wystarczającego wsparcia wraca do rotation. Nie jest to pełny SLAM. Nieudana estymacja daje zero oraz flagę valid=false; takie pary pozostają w głównych metrykach.</li>
<li>Stratyfikacja z DEM: micro 2–30°/s, fast >180°/s, still <2°/s; stationary oznacza przesunięcie <5 jednostek gry/s, walking >50 jednostek/s; shooting to ±0,1 s od weapon_fire. To etykiety warunków ruchu, nie etykiety cheatowania. Maska skoków >30°/tick jest diagnostyką z DEM, nie ręcznie potwierdzoną etykietą cięcia; może obejmować bardzo szybkie ruchy. Wyniki all obejmują również te fragmenty.</li>
<li>W fast-motion-events.csv zapisano amplitudę oraz przesunięcie czasowe szczytów szybkich ruchów, z tolerancją wyszukiwania ±0,1 s. Wszystkie cechy okien są w window-features.csv. Cechy surowych pochodnych bywają szczególnie podatne na szum; ich przydatność musi wynikać z wyników, nie z samej możliwości ich policzenia.</li>
<li>Brak modelu, potwierdzonych etykiet aimbota i niezależnej próby trening/test. Nie można z tych pięciu filmów wyznaczyć czułości, precyzji ani poziomu fałszywych alarmów detektora.</li></ul>
<h2>5. Pliki do budowy modelu i odtworzenia testu</h2><ul><li><a href="results.json">Metryki, kalibracje, wyniki per film, rankingi Spearmana i wersje bibliotek</a></li><li><a href="selection.json">Źródła i granice klatek</a></li><li><a href="window-features.csv">Cechy w oknach 1 s</a></li><li><a href="feature-schema.json">Schemat cech i rozdzielenie wejść od danych referencyjnych DEM</a></li><li><a href="paired-comparisons.json">Porównania wariantów z bootstrapem po pięciu niezależnych meczach</a></li><li><a href="fast-motion-events.csv">Szybkie ruchy: amplituda i timing</a></li><li><a href="fps-sampling-results.json">Wpływ samego FPS</a></li><li><a href="fps-sampling-features.csv">Próbkowanie: wszystkie okna</a></li><li><a href="fps-index-check.json">Sprawdzenie rzeczywistego wyboru klatek FFmpeg</a></li><li><a href="geometry-check.json">Kontrola geometrii obrotu</a> i <a href="translation-check.json">kontrola obrotu z translacją</a></li></ul>
<p>Odtworzenie z katalogu optical_flow: <code>.venv\\Scripts\\python scripts/optical_flow_study.py prepare --input-root KATALOG_DANYCH</code>, następnie <code>extract --engine lk</code>, <code>extract --engine raft</code>, <code>evaluate</code>. Dwa procesy ekstrakcji mogą pracować równolegle po zakończeniu prepare. Wyniki są buforowane według identyfikatora źródła i wersji algorytmu.</p>
<p>Ekstrakcja z dowolnego obsługiwanego filmu 16:9 CS2 bez DEM: <code>.venv\\Scripts\\python scripts/extract_camera_features.py --input clip.mp4 --output features.csv --engine lk --width 1280</code>. Opcja <code>--hfov</code> określa poziome FOV. Skrypt wykorzystuje rzeczywiste PTS klatek i zapisuje brak pomiaru jako NaN z flagą valid=false; konserwatywna flaga suspected_cut nie jest zwalidowanym klasyfikatorem cięć. Nie ma adaptacyjnej obsługi lunety.</p>
<p>Źródła metod: <a href="https://docs.pytorch.org/vision/stable/auto_examples/others/plot_optical_flow.html">Torchvision RAFT</a>, <a href="https://docs.opencv.org/4.x/d9/d0c/group__calib3d.html">OpenCV camera geometry</a>.</p></html>'''
    for k,v in [('SAMPLING',''.join(srows)),('SMOOTH',''.join(smoothrows)),('ROWS',''.join(rows)),('FEATURES',''.join(frows)),
                ('ROBUST',''.join(robustrows)),('GLOBAL',''.join(globalrows)),('EVENTS',''.join(erows)),('SOURCES',''.join(source_rows))]:htmltext=htmltext.replace(k,v)
    htmltext=htmltext.replace('<h2>1. Utrata informacji przez sam FPS</h2>',conclusion+'<h2>1. Utrata informacji przez sam FPS</h2>')
    if len(agg)!=16 or any(a['clips']!=5 for a in agg):
        htmltext=htmltext.replace('<h1>', '<p class="note"><b>WYNIKI CZĘŚCIOWE:</b> trwa przeliczanie pozostałych wariantów. Nie porównuj agregatów o różnej liczbie klipów.</p><h1>',1)
    (OUT/'report.html').write_text(htmltext,encoding='utf-8')
    log('Report ready',OUT/'report.html')


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    cv2.setNumThreads(4)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('stage',choices=['prepare','extract','evaluate'])
    ap.add_argument('--engine',choices=['lk','raft'],default='lk')
    ap.add_argument('--input-root', type=Path, default=Path.cwd(), help='Root of the historical input dataset for prepare.')
    a=ap.parse_args()
    if a.stage=='prepare':prepare(a.input_root.resolve())
    elif a.stage=='extract':extract(a.engine)
    else:evaluate()


if __name__=='__main__':main()
