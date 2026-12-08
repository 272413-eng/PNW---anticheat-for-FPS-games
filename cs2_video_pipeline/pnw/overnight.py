"""Bounded overnight fallback: source-positive comparison sample, then full games.

All four profiles use the same original DEM, player identities and two-tick
alignment. Rendering starts only with explicit `run`; status is read-only.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import psutil
from .acquire import atomic_json,sha256
from .render_jobs import ROOT,load_config,load_json,job_path,exclusive_lock,now
from .render_specs import PROFILES
from .render_team import create_plan,compact_work
from .xguardian_bounded import directory_bytes

DEFAULT=ROOT/'data/grant-comparison'


@contextmanager
def awake_system():
    """Keep the machine working overnight; let the monitor turn off normally."""
    if os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        if not kernel.SetThreadExecutionState(0x80000001):
            raise OSError('Could not keep the system awake for rendering')
    try:yield
    finally:
        if os.name=='nt':kernel.SetThreadExecutionState(0x80000000)


def stop_owned(child,client):
    from .render_pipeline import stop_child_tree
    stop_child_tree(child)
    exe=(Path(client)/'game/bin/win64/cs2.exe').resolve()
    owned=[]
    for p in psutil.process_iter(['exe']):
        try:
            if p.info['exe'] and Path(p.info['exe']).resolve()==exe:p.terminate();owned.append(p)
        except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    _,alive=psutil.wait_procs(owned,timeout=5)
    for p in alive:
        try:p.kill()
        except (psutil.NoSuchProcess,psutil.AccessDenied):pass


def snapshot(root,**values):
    values.update(updated_at=now(),pid=os.getpid());atomic_json(root/'state.json',values);return values


def watch(root,command,logpath,client,deadline,timeout=14400):
    begin=time.monotonic();peak_ram=peak_gpu=peak_files=0
    with logpath.open('a',encoding='utf-8') as log:
        child=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        try:
            while child.poll() is None:
                if (root/'STOP.request').exists() or time.monotonic()>deadline or time.monotonic()-begin>timeout:
                    stop_owned(child,client);return dict(code=2,stop_reason='stop_or_deadline',wall_seconds=time.monotonic()-begin,
                        peak_rss_sum_bytes=peak_ram,peak_device_gpu_mib=peak_gpu,peak_managed_bytes=peak_files)
                try:
                    processes=psutil.Process(child.pid).children(recursive=True)+[psutil.Process(child.pid)]
                    for p in psutil.process_iter(['exe']):
                        if p.info['exe'] and Path(p.info['exe']).resolve()==Path(client)/'game/bin/win64/cs2.exe':processes.append(p)
                    unique={p.pid:p for p in processes};rss=0
                    for p in unique.values():
                        try:rss+=p.memory_info().rss
                        except (psutil.NoSuchProcess,psutil.AccessDenied):pass
                    peak_ram=max(peak_ram,rss)
                    sample=subprocess.run(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=5)
                    if sample.returncode==0:peak_gpu=max(peak_gpu,int(sample.stdout.splitlines()[0]))
                except (psutil.NoSuchProcess,psutil.AccessDenied,OSError,ValueError,subprocess.TimeoutExpired):pass
                used=directory_bytes(root,volatile=True)+directory_bytes(Path(client)/'game/csgo/csdm/movie',volatile=True)
                peak_files=max(peak_files,used)
                atomic_json(root/'live-metrics.json',dict(child_pid=child.pid,wall_seconds=time.monotonic()-begin,peak_rss_sum_bytes=peak_ram,
                    peak_device_gpu_mib=peak_gpu,peak_managed_bytes=peak_files,updated_at=now()))
                time.sleep(5)
        except BaseException:stop_owned(child,client);raise
    return dict(code=child.returncode,wall_seconds=time.monotonic()-begin,peak_rss_sum_bytes=peak_ram,
        peak_device_gpu_mib=peak_gpu,peak_managed_bytes=peak_files,
        measurement_note='Five-second samples. RSS sums can double-count shared pages; GPU memory is device-wide, not per-process.')


def run(root=DEFAULT,max_games=5,hours=6):
    root=Path(root).resolve();root.mkdir(parents=True,exist_ok=True);(root/'configs').mkdir(exist_ok=True)
    with exclusive_lock(root/'.overnight.lock'),awake_system():
        if (root/'STOP.request').exists():raise RuntimeError('STOP.request present; remove it explicitly to resume')
        plan=create_plan(5);jobs=plan['workers'][0]['jobs'];sources={j['sha256']:j for j in jobs}
        positive=next(j for j in sources.values() if j['source_positive'])
        ordered=[positive]+[j for j in sources.values() if j['sha256']!=positive['sha256']]
        ordered=ordered[:max_games]
        client=(ROOT/'data/cs2-workers/team-proof').resolve()
        if not (client/'game/bin/win64/cs2.exe').exists():raise RuntimeError('Isolated verified client is missing')
        versions=load_json(ROOT/'configs/cs2-historical-versions.json')
        version=next(v for v in versions if v['demo_patch_version']=='13983');version['installed_client_root']=str(client)
        atomic_json(root/'configs/versions.json',[version])
        for source in ordered:
            if sha256(source['source_path'])!=source['sha256']:raise ValueError('Source DEM hash mismatch')
            from demoparser2 import DemoParser
            events=DemoParser(source['source_path']).parse_event('round_announce_match_start')
            if events.empty:raise ValueError('No explicit match-start event; do not guess the full-render start')
            source['match_start_tick']=int(events['tick'].min())
            source['full_capture_minimum_tick']=source['match_start_tick']+64
        atomic_json(root/'source-selection.json',dict(created_at=now(),positive_source=positive,sources=ordered,
            label_scope='Source-labeled cheating player in this exact match; not a cheating label for every POV',
            identity_limitation='Source Steam IDs lost precision; exact player/POV label join is not verified'))
        tasks=[]
        # Secure a useful four-profile sample before spending time on full matches.
        for variant in PROFILES:tasks.append((positive,variant,20))
        for source in ordered:
            for variant in PROFILES:tasks.append((source,variant,None))
        deadline=time.monotonic()+hours*3600;results=[]
        previous={r['task']:r for r in load_json(root/'results.json')} if (root/'results.json').exists() else {}
        if (root/'results.json').exists():
            history=root/'attempt-history';history.mkdir(exist_ok=True)
            atomic_json(history/f'before-resume-{time.time_ns()}.json',dict(results=list(previous.values()),
                state=load_json(root/'state.json') if (root/'state.json').exists() else {},
                live_metrics=load_json(root/'live-metrics.json') if (root/'live-metrics.json').exists() else {}))
        valid_keys={s['sha256'][:12]+'-'+v+('-sample' if p else '-full') for s,v,p in tasks}
        from .render_pipeline import verify_outputs
        # Preserve completed tasks anywhere in the queue, including games that
        # occur after the first task being retried.
        for key,prior in previous.items():
            if key in valid_keys and prior.get('status') in ('complete','complete_with_review'):
                verify_outputs(load_json(Path(prior['output'])/'job.json'));results.append(prior)
        atomic_json(root/'results.json',results)
        for number,(source,variant,probe) in enumerate(tasks,1):
            if time.monotonic()>deadline or (root/'STOP.request').exists():break
            taskkey=source['sha256'][:12]+'-'+variant+('-sample' if probe else '-full')
            prior=previous.get(taskkey)
            if prior and prior.get('status') in ('complete','complete_with_review'):
                continue
            cfg=load_config();cfg.update(PROFILES[variant],variant_id=variant,versions=str(root/'configs/versions.json'),
                archive_root=str(client.parent),output_root=str(root/'sample' if probe else root/'full/match-live'),
                max_batch_raw_bytes=24_000_000_000,max_chunk_seconds=30,max_attempts=5,max_stalled_attempts=2,
                seek_lead_ticks=512,align_capture_ticks=2,cleanup_failed_native=True,
                pilot_control=dict(root=str(root),limit_bytes=350_000_000_000,headroom_bytes=30_000_000_000))
            if probe:cfg['probe_seconds']=probe
            else:cfg['minimum_capture_tick']=source['full_capture_minimum_tick']
            configpath=root/'configs'/(source['sha256'][:12]+'-'+variant+('-sample' if probe else '-full')+'.json')
            atomic_json(configpath,cfg)
            base=job_path(dict(path=source['source_path'],sha256=source['sha256']),cfg)
            snapshot(root,status='rendering',task=number,total_tasks=len(tasks),current=taskkey,results=results)
            log=root/(taskkey+'.log')
            command=[sys.executable,'-u','-m','pnw.render_pipeline','run','--config',str(configpath),source['source_path']]
            metrics=watch(root,command,log,client,deadline)
            output=base/'pipeline-result.json';result=dict(task=taskkey,variant=variant,probe_seconds=probe,source_sha256=source['sha256'],source_positive=source['source_positive'],metrics=metrics,output=str(base))
            if prior:
                result['previous_attempt_metrics']=prior.get('previous_attempt_metrics',[])+[prior['metrics']]
                metrics['all_recorded_attempts_wall_seconds']=metrics['wall_seconds']+sum(m['wall_seconds'] for m in result['previous_attempt_metrics'])
            if metrics['code']==0 and output.exists():
                from .render_pipeline import verify_outputs
                result['verification']=verify_outputs(load_json(base/'job.json'))
                result['status']=result['verification']['status']
                if not probe:result['intermediate_bytes_removed']=compact_work(base)
            else:
                result['status']='failed';result['log']=str(log)
                if (base/'pipeline-state.json').exists():result['failure']=load_json(base/'pipeline-state.json')
                if metrics.get('stop_reason') and (base/'job.json').exists():
                    from .render_pipeline import cleanup_native_job
                    try:result['native_cleanup']=cleanup_native_job(load_json(base/'job.json'),discard_unencoded=True)
                    except Exception as error:result['native_cleanup_error']=str(error)
            results.append(result);atomic_json(root/'results.json',results)
            from .grant_report import export
            export(root)
            # Abort an unsupported profile instead of filling the disk with retries.
            if result.get('failure',{}).get('status') in ('needs_storage_budget','stopped'):break
        completed=sum(r['status'] in ('complete','complete_with_review') for r in results)
        final_status=('finished' if completed==len(tasks) else 'finished_with_failures') if len(results)==len(tasks) else 'stopped_or_deadline'
        return snapshot(root,status=final_status,results=results,completed_tasks=completed,total_tasks=len(tasks))


def status(root=DEFAULT):
    root=Path(root)
    if not (root/'state.json').exists():return dict(status='not_started')
    value=load_json(root/'state.json');results=value.pop('results',[])
    value['results']=[{k:r.get(k) for k in ('task','status','output')} for r in results]
    value['completed_tasks']=sum(r['status'] in ('complete','complete_with_review') for r in results)
    try:value['worker_alive']='pnw.overnight' in psutil.Process(value['pid']).cmdline()
    except (psutil.NoSuchProcess,psutil.AccessDenied):value['worker_alive']=False
    if value['status']=='rendering' and not value['worker_alive']:
        value['saved_status']=value['status'];value['status']='interrupted_worker_exit'
    if (root/'live-metrics.json').exists():value['live_metrics']=load_json(root/'live-metrics.json')
    value['report']=str(root/'REPORT.md');value['manifest']=str(root/'manifest.jsonl')
    return value


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('action',choices=['run','status','stop'])
    ap.add_argument('--root',default=str(DEFAULT));ap.add_argument('--max-games',type=int,default=5,choices=range(1,6));ap.add_argument('--hours',type=float,default=6)
    args=ap.parse_args();root=Path(args.root)
    if not 0<args.hours<=12:ap.error('--hours must be greater than zero and at most 12')
    if args.action=='run':print(json.dumps(run(root,args.max_games,args.hours),ensure_ascii=False,indent=2))
    elif args.action=='stop':root.mkdir(parents=True,exist_ok=True);(root/'STOP.request').touch();print('Stop requested')
    else:print(json.dumps(status(root),indent=2))


if __name__=='__main__':main()
