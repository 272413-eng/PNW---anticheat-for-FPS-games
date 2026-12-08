"""Apply inspected loading-fade cuts after native collection has finished.

Original chunks are retained. The render driver then rebuilds affected MP4s
without launching the game or collecting their frames again.
"""
from datetime import datetime
import json
import msvcrt
from pathlib import Path
import shutil
import subprocess
import av
from render_full_demo_10pov import BASE,FFMPEG
from render_context import JOB
from validate_video_gpu import validate_video_gpu


def main():
    with (BASE/'.render.lock').open('a+b') as held:
        held.seek(0)
        try:msvcrt.locking(held.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise SystemExit('The renderer is still running; wait for the saved checkpoint.')
        state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
        if any(c['status']!='encoded' for p in state['players'] for c in p['chunks']):
            raise SystemExit('Native collection has not finished for all players.')
        plan=json.loads((BASE/'_work/loading-session-trims.json').read_text())['candidates']
        if any(r['loading_detected'] and r['trim_leading_frames'] is None for r in plan):
            raise SystemExit('A loading interval needs explicit continuation review before applying cuts.')
        backup=BASE/'manifest.before-loading-cuts.json'
        if not backup.exists():shutil.copy2(BASE/'manifest.json',backup)
        fps=state['output_fps'];out=BASE/'_work'/f'clean-{fps}fps';out.mkdir(exist_ok=True);changed=[]
        audit_path=BASE/'pov-audit.json'
        audit=json.loads(audit_path.read_text()) if audit_path.exists() else {'chunks':{}}
        for row in plan:
            cut=row['trim_leading_frames']
            if not cut:continue
            player=next(p for p in state['players'] if p['number']==row['player'])
            chunk=next(c for c in player['chunks'] if c['number']==row['chunk'])
            if chunk['video']!=row['video']:raise RuntimeError('The scanned source changed; rescan before trimming.')
            wanted=chunk['validation']['decoded_frames']-cut
            if wanted<1:raise RuntimeError('A full loading-only chunk requires an explicit exclusion decision.')
            source=Path(chunk['video']);target=out/f"p{player['number']:02d}_{chunk['number']:04d}.mp4";partial=target.with_suffix('.partial.mp4')
            with target.with_suffix('.trim.log').open('w',encoding='utf-8') as log:
                subprocess.run([FFMPEG,'-hide_banner','-nostdin','-y','-hwaccel','cuda','-hwaccel_output_format','cuda','-i',str(source),
                    '-vf',f'trim=start_frame={cut},setpts=PTS-STARTPTS,fps={fps}',
                    '-af',f'atrim=start={cut/fps},asetpts=PTS-STARTPTS,apad','-frames:v',str(wanted),'-t',str(wanted/fps),
                    '-c:v','h264_nvenc','-preset','p4',*(['-rc','cbr','-b:v',str(JOB['video_bitrate_kbps'])+'k','-maxrate',str(JOB['video_bitrate_kbps'])+'k','-bufsize',str(JOB['video_bitrate_kbps']*2)+'k'] if JOB and JOB.get('video_bitrate_kbps') else ['-rc','constqp','-qp','18']),'-profile:v','high',
                    '-c:a','aac','-b:a','128k','-movflags','+faststart',str(partial)],stdout=log,stderr=subprocess.STDOUT,check=True)
            qc=validate_video_gpu(partial,wanted,fps=fps,width=state['resolution'][0],height=state['resolution'][1]);partial.replace(target)
            chunk.setdefault('pre_loading_cut_sources',[]).append({'video':str(source),'validation':chunk['validation']})
            total=chunk.get('trim_leading_output_frames',0)+cut
            chunk.update(video=str(target),validation=qc,trim_leading_output_frames=total,trim_leading_seconds=total/fps,
                         retained_source_start_tick_estimate=chunk['start_tick']+total/fps*64,
                         loading_cut={'additional_frames':cut,'fps':fps,'source':str(source),'clean_preview':row.get('clean_preview')})
            audit['chunks'].pop(f"p{player['number']:02d}_{chunk['number']:04d}",None)
            if player['number'] not in changed:
                player['validation_before_loading_cuts']=player.pop('validation',None);player['status']='needs_rebuild';changed.append(player['number'])
            print('Trimmed',player['number'],chunk['number'],cut,'frames',flush=True)
        # References in new native-30 sessions can themselves contain the fade.
        # Refresh them from clean footage and recheck only those players.
        ref_backup=BASE/'_work/references-before-loading-cuts';ref_backup.mkdir(exist_ok=True)
        for player in state['players']:
            if not JOB and player['number']<5:continue  # Preserve the pilot's inspected references.
            first=player['chunks'][0];ref=BASE/'_work'/f"p{player['number']:02d}_0000.png"
            if ref.exists() and not (ref_backup/ref.name).exists():shutil.copy2(ref,ref_backup/ref.name)
            sample=min(fps,first['validation']['decoded_frames']//2)
            with av.open(first['video']) as video:
                stream=video.streams.video[0];stream.codec_context.thread_count=4;stream.thread_type='AUTO'
                for i,frame in enumerate(video.decode(video=0)):
                    if i==sample:
                        temp=ref.with_suffix('.partial.png');frame.to_image().save(temp);temp.replace(ref);break
            audit['chunks']={k:v for k,v in audit['chunks'].items() if v['player']!=player['number']}
        if audit_path.exists():shutil.copy2(audit_path,BASE/'pov-audit.before-loading-cuts.json')
        audit_path.write_text(json.dumps(audit,indent=2)+'\n')
        state['status']='postprocessing_loading_cuts'
        state['loading_cleanup']={'applied_at':datetime.now().astimezone().isoformat(),'affected_players':changed,
                                  'original_chunks_preserved':True,'plan':str(BASE/'_work/loading-session-trims.json')}
        temp=BASE/'manifest.json.tmp';temp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temp.replace(BASE/'manifest.json')
        print('Rebuild players',','.join(map(str,changed)),flush=True)


if __name__=='__main__':main()
