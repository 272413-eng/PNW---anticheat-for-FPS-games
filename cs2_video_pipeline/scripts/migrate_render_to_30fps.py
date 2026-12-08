"""Reuse all verified 60 FPS clips, prepare a resumable native-32/final-30 plan."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import msvcrt
from render_full_demo_10pov import BASE,FFMPEG,align_spans_for_32fps
from validate_video_gpu import validate_video_gpu

lock=threading.RLock();progress_file=BASE/'30fps-migration-progress.json'


def main():
    with (BASE/'.render.lock').open('a+b') as held:
        held.seek(0)
        try:msvcrt.locking(held.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise SystemExit('Wait for the old renderer to finish stopping.')
        snapshot=BASE/'manifest.before-30fps.json'
        if not snapshot.exists():snapshot.write_bytes((BASE/'manifest.json').read_bytes())
        original=json.loads(snapshot.read_text(encoding='utf-8'))
        state=copy.deepcopy(original)
        cache=json.loads(progress_file.read_text()) if progress_file.exists() else {}
        out=BASE/'_work/30fps';out.mkdir(exist_ok=True)
        backups=BASE/'_work/original-60fps';backups.mkdir(exist_ok=True)
        for player in original['players']:
            file=Path(player['output'])
            if player['status']=='complete' and file.exists() and not (backups/file.name).exists():os.link(file,backups/file.name)

        def convert(player,chunk):
            key=f"p{player['number']:02d}_{chunk['number']:04d}"
            source=Path(chunk['video']);target=out/(key+'.mp4')
            if key in cache and target.exists() and target.stat().st_size==cache[key]['validation']['bytes']:return key,cache[key]
            wanted=round(chunk['validation']['decoded_frames']/2);partial=target.with_suffix('.partial.mp4')
            command=[FFMPEG,'-hide_banner','-nostdin','-y','-hwaccel','cuda','-hwaccel_output_format','cuda','-i',str(source),
                     '-vf','fps=30','-frames:v',str(wanted),'-af','apad','-t',str(wanted/30),
                     '-c:v','h264_nvenc','-preset','p4','-rc','constqp','-qp','18','-profile:v','high','-level:v','3.1',
                     '-c:a','aac','-b:a','128k','-movflags','+faststart',str(partial)]
            begin=time.monotonic()
            with target.with_suffix('.conversion.log').open('w',encoding='utf-8') as log:
                subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
            qc=validate_video_gpu(partial,wanted,fps=30);partial.replace(target)
            result={'video':str(target),'validation':qc,'conversion_seconds':time.monotonic()-begin}
            with lock:
                cache[key]=result
                tmp=progress_file.with_suffix('.json.tmp');tmp.write_text(json.dumps(cache,indent=2)+'\n');tmp.replace(progress_file)
            print('Converted',key,flush=True)
            return key,result

        todo=[(p,c) for p in original['players'] for c in p['chunks'] if c['status']=='encoded']
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(convert,p,c) for p,c in todo]
            results=dict(f.result() for f in as_completed(futures))
        for player in state['players']:
            if player.get('validation'):
                player['validation_60fps']=player.pop('validation')
                player['original_60fps_backup']=str(backups/Path(player['output']).name)
            for chunk in player['chunks']:
                for field in ['output_start_frame','output_end_frame_exclusive']:chunk.pop(field,None)
                if chunk['status']=='encoded':
                    key=f"p{player['number']:02d}_{chunk['number']:04d}"
                    chunk['legacy_60fps']={'video':chunk['video'],'validation':chunk['validation']}
                    chunk.update(results[key]);chunk['native_fps']=64;chunk['capture_profile_output_fps']=60
                else:
                    chunk['native_fps']=32;chunk['capture_profile_output_fps']=30
            pending=[c for c in player['chunks'] if c['status']!='encoded']
            aligned=align_spans_for_32fps([(c['start_tick'],c['end_tick'],c['controller_index']) for c in pending])
            if len(aligned)!=len(pending):raise RuntimeError('A span was too short after alignment; explicit plan adjustment required.')
            for chunk,(s,e,_) in zip(pending,aligned):
                chunk['original_scheduled_ticks']=[chunk['start_tick'],chunk['end_tick']]
                chunk['start_tick']=s;chunk['end_tick']=e
            player['planned_seconds']=sum((c['end_tick']-c['start_tick'])/64 for c in player['chunks'])
            player['status']='needs_rebuild' if not pending else 'pending'
        state.update(plan_version=3,output_fps=30,native_fps=32,status='prepared_30fps',
                     fps_change={'requested_output_fps':30,'prepared_at':datetime.now().astimezone().isoformat(),
                                 'reused_60fps_chunks':len(todo),'original_profile':{'native_fps':64,'output_fps':60}},
                     policy='Alive intervals including warmup; dead/disconnected intervals skipped. Four ticks settle, two death guard; '
                            'spans shorter than 16 ticks excluded. Pending native-32 captures aligned to even ticks with a two-tick gap. '
                            'Verified older 60 FPS clips reused at 30 FPS. No desktop capture.')
        prepared=BASE/'manifest.30fps.prepared.json';prepared.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('Prepared',len(todo),'reused clips. Commit manifest.30fps.prepared.json after checking the native-30 pilot.',flush=True)


if __name__=='__main__':main()
