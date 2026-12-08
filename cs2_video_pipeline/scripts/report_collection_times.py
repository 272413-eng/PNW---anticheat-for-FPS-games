"""Report output duration versus wall-clock frame collection, excluding final assembly/QC."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from render_full_demo_10pov import BASE, ENGINE_LOG
from render_context import JOB


def read(path):
    data=path.read_bytes()
    return data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace')


def clock(seconds):
    seconds=round(seconds);return f'{seconds//60}:{seconds%60:02d}'


def main():
    state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    launches={}
    for file in BASE.glob('batch*.log'):
        for m in re.finditer(r'(?m)^(\d\d:\d\d:\d\d) Player (\d+): rendering',read(file)):
            number=int(m[2]);launches.setdefault(number,[]).append(m[1])
    wanted={c.get('prefix'):p['number'] for p in state['players'] for c in p['chunks']+p.get('excluded_loading_chunks',[]) if c.get('prefix')}
    finishes={}
    files=list((BASE/'_work').glob('*engine*.log'))+[ENGINE_LOG]
    for file in files:
        if not file.exists():continue
        for m in re.finditer(r'(\d\d/\d\d \d\d:\d\d:\d\d).*?Finishing movie: movie/(\d{4})_[^/]+/([^.*]+)',read(file)):
            if m[3] not in wanted:continue
            number=wanted[m[3]];at=datetime.strptime(m[2]+' '+m[1],'%Y %m/%d %H:%M:%S')
            finishes[number]=max(finishes.get(number,at),at)
    rows=[]
    for player in state['players']:
        number=player['number']
        if not all(c['status']=='encoded' for c in player['chunks']):continue
        if player.get('collection_started_unix') and player.get('last_native_frame_observed_unix'):
            began=datetime.fromtimestamp(player['collection_started_unix'])
            ended=datetime.fromtimestamp(player['last_native_frame_observed_unix'])
        else:
            if number not in finishes or number not in launches:continue
            first_native=datetime.strptime(Path(player['chunks'][0]['raw_folder']).name,'%Y_%m_%d_%H_%M_%S')
            starts=[datetime.combine(first_native.date(),datetime.strptime(t,'%H:%M:%S').time()) for t in launches[number]]
            starts=[t-timedelta(days=1) if t-first_native>timedelta(hours=12) else t for t in starts]
            began=min(starts);ended=finishes[number]
        elapsed=(ended-began).total_seconds()
        if elapsed<=0:raise RuntimeError('Invalid collection clock interval.')
        seconds=sum(c['validation']['decoded_frames'] for c in player['chunks'])/state['output_fps']
        rows.append({'player':number,'name':player['name'],'video_seconds':seconds,'collection_wall_seconds':elapsed,
                     'collection_started_at':began.astimezone().isoformat(),'last_native_frame_at':ended.astimezone().isoformat(),
                     'video_seconds_per_wall_second':seconds/elapsed,'wall_seconds_per_video_minute':elapsed/seconds*60,
                     'final_mp4_complete':player['status']=='complete',
                     'capture_profile_fps':sorted({c.get('capture_profile_output_fps',60) for c in player['chunks']}),
                     'output_fps':state['output_fps'],
                     'note':('' if JOB else 'Includes an operator pause for format tests.' if number==2 else
                             'Includes the operator-requested FPS transition.' if number==4 else
                             'Includes debugging and replacement of the old exact-tick scheduler.' if number==5 else '')})
    report={'definition':'First client launch to last native frame for that POV, including loading, seeking, pauses and retries; excludes later final assembly and verification.',
            'timestamp_precision_seconds':1,'resolution':state['resolution'],'output_fps':state['output_fps'],
            'native_fps':state.get('native_fps'),'video_bitrate_kbps':JOB.get('video_bitrate_kbps') if JOB else None,'players':rows}
    temp=BASE/'collection-metrics.json.tmp';temp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temp.replace(BASE/'collection-metrics.json')
    lines=['# Czas filmu a czas zebrania klatek','',
           'Od pierwszego uruchomienia klienta dla danego gracza do zapisania ostatniej klatki. Wliczono wczytywanie, przeskoki, przerwy i wznowienia. Późniejsze łączenie i kontrola MP4 są poza tą metryką. Dokładność znaczników w logu: 1 s.','',
           '| Gracz | Czas filmu | Zebranie klatek | Tempo | Sekundy pracy na minutę filmu | Profil zbierania |','|---|---:|---:|---:|---:|---:|']
    for row in rows:lines.append(f"| {row['player']:02d} {row['name']} | {clock(row['video_seconds'])} | {clock(row['collection_wall_seconds'])} | {row['video_seconds_per_wall_second']:.2f}× | {row['wall_seconds_per_video_minute']:.1f} | {' / '.join(str(f) for f in row['capture_profile_fps'])} FPS |")
    if not JOB:lines += ['','Gracz 02: pomiar obejmuje również przerwę na testy formatu AVI. Gracz 04: zmiana FPS w trakcie zbierania. Gracz 05: diagnostyka i wymiana harmonogramu poleceń. '
              'Wcześniej zebrane fragmenty 60 FPS zostały wykorzystane w filmach 30 FPS. Ich czas zbierania pozostaje pomiarem starego profilu.','']
    temp=BASE/'collection-times.md.tmp';temp.write_text('\n'.join(lines),encoding='utf-8');temp.replace(BASE/'collection-times.md')
    for row in rows:print(row['player'],clock(row['video_seconds']),clock(row['collection_wall_seconds']),round(row['video_seconds_per_wall_second'],3))


if __name__=='__main__':main()
