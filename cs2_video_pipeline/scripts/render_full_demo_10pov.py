"""Render all players' alive intervals, encode continuously, and concatenate one MP4 per player."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

import av
import imageio_ffmpeg
import numpy as np
import pandas as pd
import psutil
from validate_video_gpu import validate_video_gpu
from hlae_frame_scheduler import write_schedule
from render_context import (ROOT, CLIENT, HLAE, MATCH, DEMO, BASE, RAW, ENGINE_LOG,
                            NATIVE_FPS, OUTPUT_FPS, STOP_TICK, SOURCE_SHA256,
                            MINIMUM_FREE_GIB, JOB, WIDTH, HEIGHT, spectator_command)
sys.path.insert(0,str(ROOT))
from pnw.render_specs import frame_batches

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
LOCK = threading.RLock()


def align_spans_for_32fps(spans):
    aligned=[[(s+1)//2*2,e//2*2,controller] for s,e,controller in spans]
    for i in range(len(aligned)-1):
        if aligned[i+1][0]-aligned[i][1]<2:
            aligned[i][1]=aligned[i+1][0]-2
    return [(s,e,c) for s,e,c in aligned if e-s>=16]


def main():
    # Windows' redirected default code page cannot represent all player names.
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--smoke', action='store_true')
    ap.add_argument('--plan', action='store_true')
    ap.add_argument('--players', default='1,2,3,4,5,6,7,8,9,10')
    args = ap.parse_args()
    out = BASE / '_smoke_30fps' if args.smoke else BASE
    out.mkdir(parents=True, exist_ok=True)
    work = out / '_work'
    work.mkdir(exist_ok=True)
    manifest = out / 'manifest.json'
    selected = {int(x) for x in args.players.split(',')}
    data = pd.read_parquet(BASE / 'player-timeline.parquet')
    controllers = pd.read_parquet(BASE / 'controller-timeline.parquet')
    data = data.merge(controllers[['tick','steamid','controller_index']],on=['tick','steamid'],validate='one_to_one')
    identities = {str(p['steamid']):p for p in json.loads((BASE / 'players.json').read_text(encoding='utf-8'))}

    state = json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else None
    if state and state.get('source_demo_sha256') != SOURCE_SHA256:
        raise RuntimeError('The render manifest belongs to another DEM.')
    if state and state.get('output_fps') != OUTPUT_FPS:
        raise RuntimeError('Existing clips need the authorized 30 FPS migration before resuming.')
    if state and state.get('plan_version') != 3:
        if any(c['status'] != 'pending' for p in state['players'] for c in p['chunks']):
            raise RuntimeError('An older render plan contains results; preserve those before changing its version.')
        manifest.replace(manifest.with_name('manifest.before-camera-fix.json'))
        state = None
    if state is None:
        players = []
        for sid, d in data.groupby('steamid'):
            d = d.sort_values('tick')
            uid = int(d['user_id'].iloc[0])
            identity = identities[str(sid)]
            number = identity.get('number', uid)
            ticks = d['tick'].to_numpy()
            alive = (d['is_alive'].fillna(False) & d['team_num'].isin([2,3]) & d['controller_index'].between(1,16382)).to_numpy()
            controller_ids = d['controller_index'].to_numpy()
            runs = []
            start = None
            prev = None
            current_controller = None
            for tick, live, controller in zip(ticks, alive, controller_ids):
                tick = int(tick)
                controller = int(controller) if pd.notna(controller) else 16383
                if start is not None and (not live or controller != current_controller or (prev is not None and tick-prev > 64)):
                    runs.append((start, tick if prev is not None and tick-prev <= 64 else prev+1, current_controller))
                    start = None
                if live and start is None:
                    start = tick
                    current_controller = controller
                prev = tick
            if start is not None:
                runs.append((start, min(STOP_TICK, int(ticks[-1])+1), current_controller))
            spans = []
            for s,e,controller in runs:
                # Allow the camera four ticks to settle; stop before the death update.
                s,e = max(JOB.get('minimum_capture_tick',128) if JOB else 128,s+4), min(STOP_TICK-2,e-2)
                if e-s >= 16:
                    while s < e:
                        end = min(e,s+(JOB.get('max_chunk_seconds',45) if JOB else 45)*64)
                        if 0 < e-end < 16:
                            end = e
                        spans.append((s,end,controller))
                        s = end
            spans=align_spans_for_32fps(spans) if NATIVE_FPS==32 or (JOB and JOB.get('align_capture_ticks')==2) else spans
            if JOB and JOB.get('probe_seconds'):
                length = JOB['probe_seconds']*64
                threshold = min(120*64, STOP_TICK//4)
                probe = next(((s,s+length,c) for s,e,c in spans if s>=threshold and e-s>=length),None)
                if probe is None:
                    raise RuntimeError(f'No long enough alive interval for player {number} probe.')
                spans = [probe]
            if args.smoke:
                spans = [(17064,17704,int(d.loc[d.tick.eq(17064),'controller_index'].iloc[0]))]
            if not spans:
                raise RuntimeError(f'No renderable alive interval for player {number}.')
            name = identity['name']
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:40]
            chunks = [{'number':i,'start_tick':s,'end_tick':e,'controller_index':controller,'status':'pending',
                       'native_fps':NATIVE_FPS,'capture_profile_output_fps':OUTPUT_FPS}
                      for i,(s,e,controller) in enumerate(spans)]
            players.append({'number':number,'steamid':str(sid),'name':name,'user_id':uid,
                            'user_ids':sorted(int(v) for v in d['user_id'].dropna().unique()),
                            'output':str(out/f'{number:02d}_{safe}.mp4'),
                            'status':'pending','chunks':chunks,
                            'planned_seconds':sum(e-s for s,e,_ in spans)/64})
        state = {'plan_version':3,'demo':str(DEMO),'source_demo_ticks':STOP_TICK,'source_demo_seconds':STOP_TICK/64,
                 'source_demo_sha256':SOURCE_SHA256,
                 'output_fps':OUTPUT_FPS,'native_fps':NATIVE_FPS,'resolution':[WIDTH,HEIGHT],
                 'minimum_capture_tick':JOB.get('minimum_capture_tick',128) if JOB else 128,
                 'policy':'Alive intervals at or after minimum_capture_tick; dead/disconnected intervals skipped. '
                          'Four ticks camera settling and two ticks death guard per life; spans shorter than 16 ticks excluded. '
                          'Pending captures aligned to two-tick boundaries, with at least two ticks between clips. No desktop capture.',
                 'players':sorted(players,key=lambda p:p['number']),'status':'planned'}
        if JOB:
            state.update(source_demo=JOB['source_demo'],version=JOB['version'],profile=JOB['profile'])

    def save():
        with LOCK:
            temp = manifest.with_suffix('.json.tmp')
            temp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            temp.replace(manifest)

    state['scheduler']='HLAE mirv_cmd crossed-tick callbacks on the game render thread'
    state['csdm_polling_plugin_enabled']=False

    def say(msg):
        print(time.strftime('%H:%M:%S'), msg, flush=True)

    save()
    if args.plan:
        for p in state['players']:
            say(f"Player {p['number']}: {len(p['chunks'])} intervals, {p['planned_seconds']/60:.2f} minutes")
        return

    def validate(path, expected=None, preview=None):
        count = 0
        motion = []
        prev = None
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 4
            stream.thread_type = 'AUTO'
            if (stream.width,stream.height)!=(WIDTH,HEIGHT) or stream.average_rate != OUTPUT_FPS:
                raise RuntimeError(f'Wrong video format: {path}')
            for frame in container.decode(video=0):
                if count % OUTPUT_FPS == 0:
                    small = frame.reformat(width=160,height=90,format='gray').to_ndarray()
                    if prev is not None:
                        motion.append(float(np.abs(small.astype(float)-prev.astype(float)).mean()))
                    prev = small
                if preview is not None and count == min(OUTPUT_FPS*2,(expected or OUTPUT_FPS*4)//2):
                    preview_temp=preview.with_suffix('.partial.png')
                    frame.to_image().save(preview_temp)
                    preview_temp.replace(preview)
                count += 1
        if expected is not None and abs(count-expected)>1:
            raise RuntimeError(f'Frame count {count} != {expected}: {path}')
        return {'decoded_frames':count,'seconds':count/OUTPUT_FPS,
                'mean_sampled_motion':float(np.mean(motion)) if motion else None,
                'bytes':path.stat().st_size,'full_decode_ok':True}

    def encode_chunk(player,chunk,folder,prefix,frame_count):
        begin = time.monotonic()
        folder = folder.resolve()
        if not folder.is_relative_to(RAW.resolve()):
            raise RuntimeError('Raw directory outside the renderer workspace')
        frames = sorted(folder.glob(prefix+'*.tga'))
        native_fps=chunk.get('native_fps',NATIVE_FPS)
        expected = round((chunk['end_tick']-chunk['start_tick'])*native_fps/64)
        if len(frames)!=frame_count or abs(frame_count-expected)>2:
            raise RuntimeError(f'Native frame mismatch for {prefix}: {len(frames)}, {frame_count}, expected {expected}')
        target = work/f"p{player['number']:02d}_{chunk['number']:04d}.mp4"
        partial = target.with_suffix('.partial.mp4')
        wanted = round(frame_count*OUTPUT_FPS/native_fps)
        log = target.with_suffix('.encode.log')
        command = [FFMPEG,'-hide_banner','-nostdin','-y','-framerate',str(native_fps),
                   '-i',str(folder/(prefix+'%04d.tga')),'-i',str(folder/(prefix+'.wav')),
                   '-vf',f'fps={OUTPUT_FPS}','-frames:v',str(wanted),'-af','apad',
                   '-t',str(wanted/OUTPUT_FPS),'-c:v','h264_nvenc','-preset','p4',
                   *(['-rc','cbr','-b:v',str(JOB['video_bitrate_kbps'])+'k','-maxrate',str(JOB['video_bitrate_kbps'])+'k','-bufsize',str(JOB['video_bitrate_kbps']*2)+'k'] if JOB and JOB.get('video_bitrate_kbps') else ['-rc','constqp','-qp','18']),'-profile:v','high',
                   '-pix_fmt','yuv420p','-c:a','aac','-b:a','128k',
                   '-movflags','+faststart',str(partial)]
        with log.open('w',encoding='utf-8') as f:
            result = subprocess.run(command,stdout=f,stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f'Encoder failed: {log}')
        preview = None
        if chunk['number']==0 or (17000 <= chunk['start_tick'] <= 22000) or (75000 <= chunk['start_tick'] <= 79000):
            preview = work/f"p{player['number']:02d}_{chunk['number']:04d}.png"
        qc = validate(partial,wanted,preview)
        partial.replace(target)
        with LOCK:
            chunk.update(status='encoded',native_frames=frame_count,video=str(target),
                         validation=qc,encode_and_qc_seconds=time.monotonic()-begin,
                         raw_folder=str(folder),prefix=prefix,scheduler='hlae_frame_callback')
            save()
        # Only remove this job's generated frames after its MP4 has fully decoded.
        for file in frames+[folder/(prefix+'.wav')]:
            if file.exists() and file.resolve().is_relative_to(RAW.resolve()) and file.name.startswith(prefix):
                file.unlink()
        try:
            folder.rmdir()  # Fails harmlessly when another movie shares the timestamp directory.
        except OSError:
            pass
        say(f"Player {player['number']}: encoded segment {chunk['number']+1}/{len(player['chunks'])}")

    needs_camera_adapter = not JOB or JOB['profile']['adapter'] == 'dec2023_spectator_bridge'
    if needs_camera_adapter and any(c['status'] != 'encoded' for p in state['players']
                                    if p['number'] in selected for c in p['chunks']):
        from native_spectator_bridge import install as install_spectator_bridge
    game_exe = str((CLIENT/'game/bin/win64/cs2.exe').resolve())
    def own_games():
        found=[]
        for proc in psutil.process_iter(['pid','exe']):
            try:
                if proc.info['exe'] and str(Path(proc.info['exe']).resolve()).lower()==game_exe.lower():
                    found.append(proc)
            except (psutil.Error,OSError):
                pass
        return found

    if own_games():
        raise SystemExit('The archived client is already running. Close it before starting the batch.')
    with ThreadPoolExecutor(max_workers=1) as encoders:
        for player in state['players']:
            if player['number'] not in selected or player['status']=='complete':
                continue
            pending = [c for c in player['chunks'] if c['status']!='encoded']
            batches=frame_batches(pending,WIDTH,HEIGHT,NATIVE_FPS,JOB.get('max_batch_raw_bytes') if JOB else None)
            for pending in batches:
                futures=[]
                if pending:
                    token = str(int(time.time()))[-7:]
                    actions=[]
                    first = pending[0]['start_tick']
                    lead=JOB.get('seek_lead_ticks',32) if JOB else 32
                    for cmd in ['sv_cheats 1','engine_no_focus_sleep 0','snd_mute_losefocus 0',
                                'fps_max 0','spec_autodirector 0','spec_show_xray 0','host_framerate 64']:
                        actions.append({'tick':96,'cmd':cmd})
                    if first>192:
                        actions.append({'tick':128,'cmd':f'demo_gototick {max(160,first-lead)}'})
                    prefixes={}
                    for i,chunk in enumerate(pending):
                        s,e=chunk['start_tick'],chunk['end_tick']
                        prefix=f"pnw10_{token}_p{player['number']:02d}_c{chunk['number']:04d}"
                        prefixes[prefix]=chunk
                        for cmd in ['spec_mode 1',spectator_command(chunk['controller_index']),'spec_show_xray 0']:
                            actions.append({'tick':max(96,s-2),'cmd':cmd})
                        actions.append({'tick':s,'cmd':f'host_framerate {NATIVE_FPS}; startmovie {prefix} raw framerate {NATIVE_FPS}'})
                        actions.append({'tick':e,'cmd':'endmovie; host_framerate 64'})
                        if i+1<len(pending) and pending[i+1]['start_tick']-e>lead+8:
                            actions.append({'tick':e+2,'cmd':f"demo_gototick {pending[i+1]['start_tick']-lead}"})
                    final=pending[-1]['end_tick']
                    actions.append({'tick':final,'cmd':'quit'})
                    # Sorting is stable: an old segment ends before the next starts at the same tick.
                    actions.sort(key=lambda a:a['tick'])
                    schedule=work/f"player_{player['number']:02d}_{token}.schedule.xml"
                    config_name=write_schedule(CLIENT,actions,schedule)
                    Path(str(DEMO)+'.json').write_text('[]',encoding='utf-8')
                    player['schedule_xml']=str(schedule)
                    gameinfo=CLIENT/'game/csgo/gameinfo.gi'
                    txt=gameinfo.read_text(encoding='utf-8')
                    if 'Game\tcsgo/csdm' not in txt:
                        if 'Game\tcsgo' not in txt:
                            raise RuntimeError('The archive gameinfo has an unsupported search-path layout.')
                        gameinfo.write_text(txt.replace('Game\tcsgo','Game\tcsgo/csdm\n\t\t\tGame\tcsgo',1),encoding='utf-8')
                    player['status']='rendering'
                    state['status']='running'
                    save()
                    started=time.time()
                    player.setdefault('collection_started_unix',started)
                    player.setdefault('collection_sessions',[]).append({'started_unix':started,'token':token})
                    save()
                    game_args=(f'-insecure -windowed -w {WIDTH} -h {HEIGHT} -novid -nojoy -condebug -conclearlog '
                               '+fps_max 0 +exec '+config_name+' +playdemo "'+DEMO.as_posix()+'"')
                    launcher=subprocess.Popen([str(HLAE/'HLAE.exe'),'-customLoader','-autoStart','-noGui',
                        '-hookDllPath',str(HLAE/'x64/AfxHookSource2.dll'),'-programPath',game_exe,
                        '-cmdLine',game_args],cwd=CLIENT/'game/bin/win64')
                    say(f"Player {player['number']}: rendering {len(pending)} segments ({player['planned_seconds']/60:.1f} min of video)")
                    submitted=set();position=0;buffer='';last_progress=time.monotonic();seen_game=False
                    bridged=bool(JOB and JOB['profile']['adapter']=='native_spec_player')
                    try:
                        while len(submitted)<len(pending):
                            if not bridged:
                                for proc in own_games():
                                    receipt=install_spectator_bridge(proc.pid,CLIENT)
                                    if receipt:
                                        bridged=True;player['camera_bridge']=receipt;save()
                            for future in futures:
                                if future.done():future.result()
                            if any(shutil.disk_usage(path).free<MINIMUM_FREE_GIB*1024**3 for path in (CLIENT, out)):
                                raise RuntimeError(f'Less than {MINIMUM_FREE_GIB} GiB free; stopping before disk exhaustion.')
                            if ENGINE_LOG.exists() and ENGINE_LOG.stat().st_mtime>=started:
                                if ENGINE_LOG.stat().st_size<position:position=0
                                with ENGINE_LOG.open('rb') as f:
                                    f.seek(position);more=f.read();position=f.tell()
                                buffer+=more.decode('utf-8',errors='replace')
                                lines=buffer.split('\n');buffer=lines.pop()
                                for line in lines:
                                    m=re.search(r'Finishing movie: movie/([^/]+)/([^\.]+)\.\* \[(\d+) frames @',line)
                                    if m and m[2] in prefixes and m[2] not in submitted:
                                        prefix=m[2];chunk=prefixes[prefix]
                                        chunk['native_finished_observed_unix']=time.time()
                                        player['last_native_frame_observed_unix']=chunk['native_finished_observed_unix']
                                        save()
                                        submitted.add(prefix);last_progress=time.monotonic()
                                        futures.append(encoders.submit(encode_chunk,player,chunk,RAW/m[1],prefix,int(m[3])))
                            games=own_games()
                            seen_game=seen_game or bool(games)
                            if seen_game and not games and len(submitted)<len(pending):
                                time.sleep(1)
                                raise RuntimeError(f"Player {player['number']}: game exited after {len(submitted)}/{len(pending)} native segments")
                            if launcher.poll() not in (None,0):raise RuntimeError('HLAE failed to launch')
                            if time.monotonic()-last_progress>300:raise RuntimeError('No completed native segment for 5 minutes')
                            time.sleep(.5)
                        while own_games():
                            for future in futures:
                                if future.done():future.result()
                            if time.time()-started>7200:raise RuntimeError('Game did not close after final segment')
                            time.sleep(.5)
                    except BaseException:
                        for proc in own_games():proc.terminate()
                        player['status']='interrupted';save()
                        raise
                    finally:
                        if ENGINE_LOG.exists():shutil.copyfile(ENGINE_LOG,work/f"player_{player['number']:02d}.engine.log")
                    for future in futures:future.result()
            clips=[Path(c['video']) for c in player['chunks']]
            listing=work/f"player_{player['number']:02d}.concat.txt"
            listing.write_text(''.join("file '"+str(p).replace('\\','/').replace("'","'\\''")+"'\n" for p in clips),encoding='utf-8')
            final=Path(player['output']);partial=final.with_suffix('.partial.mp4')
            with (work/f"player_{player['number']:02d}.concat.log").open('w') as log:
                subprocess.run([FFMPEG,'-hide_banner','-nostdin','-y','-f','concat','-safe','0','-i',str(listing),
                                '-c:v','copy','-c:a','aac','-b:a','128k','-af','aresample=async=1:first_pts=0',
                                '-movflags','+faststart',str(partial)],stdout=log,stderr=subprocess.STDOUT,check=True)
            expected=sum(c['validation']['decoded_frames'] for c in player['chunks'])
            validation=validate_video_gpu(partial,expected,fps=OUTPUT_FPS,width=WIDTH,height=HEIGHT)
            partial.replace(final)
            with final.open('rb') as f:validation['sha256']=hashlib.file_digest(f,'sha256').hexdigest()
            offset=0
            for c in player['chunks']:
                c['output_start_frame']=offset;offset+=c['validation']['decoded_frames'];c['output_end_frame_exclusive']=offset
            player.update(status='complete',validation=validation)
            save();say(f"PLAYER {player['number']} COMPLETE: {final.name}, {validation['seconds']/60:.2f} min")
        state['status']='complete' if all(p['status']=='complete' for p in state['players']) else 'partial'
        save()


if __name__=='__main__':
    from contextlib import nullcontext
    from pnw.render_jobs import exclusive_lock
    lock_folder = BASE/'_smoke_30fps' if '--smoke' in sys.argv else BASE
    client_lock = nullcontext() if '--plan' in sys.argv else exclusive_lock(CLIENT/'.pnw-render.lock')
    with exclusive_lock(lock_folder/'.render.lock'), client_lock:
        main()
