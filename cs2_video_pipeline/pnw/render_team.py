"""Build four portable worker packages and run their immutable render manifests."""
import argparse
import copy
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from .acquire import atomic_json,sha256
from .render_jobs import ROOT,NeedsInput,exclusive_lock,load_config,load_json,route_version,validate_client,now,inspect_source,job_path
from .render_specs import PROFILES,encoded_estimate

TEAM_NAMES={'person01':'szymon','person02':'kacper','person03':'julia','person04':'mateusz'}


def select_worker(root,name=None):
    worker=load_json(Path(root)/'worker.json')
    expected=worker.get('name')
    if expected and (not name or name.casefold()!=expected):
        raise NeedsInput('wrong_worker',f'This package belongs to {expected}; provide --name {expected}.')
    if name and name.casefold()!=TEAM_NAMES.get(worker['worker_id']):
        raise NeedsInput('wrong_worker','Name does not match the assigned worker ID.')
    return worker


def task_id(digest,variant):return hashlib.sha256((digest+':'+variant+':team-v1').encode()).hexdigest()[:24]


def distribute(records,benchmark_count=5,budget=400_000_000_000):
    if not 5<=benchmark_count<=10:raise ValueError('Choose 5 to 10 benchmark matches')
    usable=sorted(records,key=lambda r:(r['seconds'],r['sha256']))
    positives=[r for r in usable if r['source_positive']]
    if not positives:raise ValueError('At least one source-positive match is required')
    benchmark=[positives[0]]
    benchmark.extend(r for r in usable if r['sha256']!=positives[0]['sha256'])
    benchmark=benchmark[:benchmark_count]
    if len(benchmark)<benchmark_count:raise ValueError('Not enough supported matches')
    workers=[dict(worker_id=f'person{i:02d}',storage_budget_bytes=budget,jobs=[]) for i in range(1,5)]
    def add(worker,record,variant):
        profile=PROFILES[variant]
        worker['jobs'].append(dict(record,variant=variant,job_id=task_id(record['sha256'],variant),
            estimated_output_bytes=encoded_estimate(record['seconds'],profile)))
    for record in benchmark:
        for variant in PROFILES:add(workers[0],record,variant)
    assigned={r['sha256'] for r in benchmark}
    for record in sorted((r for r in usable if r['sha256'] not in assigned),key=lambda r:-r['seconds']):
        # Main owner already has the comparison matrix; balance the remaining
        # standard 720p30 jobs by video duration among all four disk budgets.
        def score(w):return sum(j['seconds']*PROFILES[j['variant']]['width']*PROFILES[j['variant']]['height']*PROFILES[j['variant']]['native_fps'] for j in w['jobs'])
        candidates=sorted(workers,key=score)
        for worker in candidates:
            projected=sum(j['estimated_output_bytes'] for j in worker['jobs'])+encoded_estimate(record['seconds'],PROFILES['720p30'])
            if projected+140_000_000_000<=budget:add(worker,record,'720p30');break
        else:raise ValueError('Assigned standard jobs do not fit four storage budgets')
    for worker in workers:
        worker.update(estimated_output_bytes=sum(j['estimated_output_bytes'] for j in worker['jobs']),
            unique_demos=len({j['sha256'] for j in worker['jobs']}),
            estimated_required_bytes=sum(j['estimated_output_bytes'] for j in worker['jobs'])+140_000_000_000)
        if worker['estimated_required_bytes']>budget:
            raise ValueError(f"{worker['worker_id']}: estimated movies + game/work reserve exceed 400 GB; use 5 matches or export completed jobs")
    return dict(schema_version=1,created_at=now(),benchmark_count=benchmark_count,
        benchmark_sha256=[r['sha256'] for r in benchmark],workers=workers,
        estimate_note='Full match duration times ten players, configured CBR plus audio and 3% margin; alive-only output can be smaller. Includes 140 GB game/runtime/temp/headroom reserve.')


def create_plan(benchmark_count=5):
    config=load_config();root=ROOT/'XGuardian-Pilot/acquisition'
    with sqlite3.connect(root/'inventory.sqlite') as db:source=[json.loads(row[0]) for row in db.execute('SELECT record FROM demos')]
    excluded_hashes=set()
    for path in (ROOT/'XGuardian-Pilot/videos').glob('*/pipeline-state.json'):
        if load_json(path).get('status')=='needs_players' and (path.parent/'job.json').exists():excluded_hashes.add(load_json(path.parent/'job.json')['source_demo_sha256'])
    unique={r['demo_sha256']:r for r in source};eligible=[];deferred=[]
    for digest,record in unique.items():
        try:
            if digest in excluded_hashes:raise NeedsInput('needs_players','Previous parser found a non-ten-player roster')
            if record.get('framing_error'):raise NeedsInput('invalid_demo','Invalid original framing')
            version,profile,client=route_version(record['header'],config)
            validate_client(client,version,profile,record['header']['map_name'])
            path=Path(record['demo_path'])
            if not path.is_file() or path.stat().st_size!=record['demo_bytes']:raise ValueError('Missing/changed input')
            eligible.append(dict(sha256=digest,source_path=str(path),original_filename=record['original_filename'],bytes=record['demo_bytes'],
                patch=record['patch_version'],map=record['header']['map_name'],seconds=record['framing']['file_info']['playback_seconds'],
                source_positive=bool(record.get('source_match_cheating_evidence')),source_evidence=record.get('source_match_cheating_evidence',[])))
        except NeedsInput as error:deferred.append(dict(sha256=digest,filename=record['original_filename'],status=error.status))
    result=distribute(eligible,benchmark_count);result['deferred']=deferred;return result


def build_packages(plan,out):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    published=[];metadata={}
    for worker in plan['workers']:
        name=worker['worker_id'];dest=out/(name+'.zip');temporary=dest.with_suffix('.zip.partial')
        worker=copy.deepcopy(worker);worker['schema_version']=1
        for j in worker['jobs']:j['input_rel']='inputs/'+j['sha256']+'/'+j['original_filename'];j.pop('source_path',None)
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
            for folder in ('pnw','scripts','configs'):
                for path in (ROOT/folder).rglob('*'):
                    if not path.is_file() or '__pycache__' in path.parts:continue
                    if folder=='configs' and path.suffix.lower() not in ('.json','.png'):continue
                    if folder=='scripts' and path.suffix.lower() not in ('.py','.ps1'):continue
                    z.write(path,path.relative_to(ROOT).as_posix())
            z.write(ROOT/'requirements.lock.txt','requirements.lock.txt')
            for folder in ('vendor/hlae-2.153.1','vendor/DepotDownloader'):
                for path in (ROOT/folder).rglob('*'):
                    if not path.is_file() or path.suffix.lower() in ('.log','.tmp'):continue
                    if 'DepotDownloader' in folder and path.name not in ('DepotDownloader.exe','LICENSE') and path.suffix.lower()!='.dll' and not path.name.endswith(('.deps.json','.runtimeconfig.json')):continue
                    z.write(path,path.relative_to(ROOT).as_posix())
            for digest in sorted({j['sha256'] for j in worker['jobs']}):
                record=next(j for j in plan['workers'][int(name[-2:])-1]['jobs'] if j['sha256']==digest)
                path=Path(record['source_path'])
                if digest not in metadata:
                    if sha256(path)!=digest:raise ValueError(f'Input checksum mismatch: {path}')
                    metadata[digest]=True
                z.write(path,'inputs/'+digest+'/'+record['original_filename'])
            z.writestr('worker.json',json.dumps(worker,ensure_ascii=False,indent=2))
            z.writestr('START.txt','PowerShell: .\\scripts\\Render-Team.ps1 -Action Initialize\nThen Calibrate, then Run -Background. One Steam account/login per person. See central docs/render-team.md.\n')
        temporary.replace(dest)
        published.append(dict(worker_id=name,file=dest.name,bytes=dest.stat().st_size,sha256=sha256(dest)))
    atomic_json(out/'release.json',dict(schema_version=1,created_at=now(),packages=published))
    atomic_json(out/'team-plan.json',plan)
    shutil.copyfile(ROOT/'scripts/Get-TeamWorker.ps1',out/'Get-TeamWorker.ps1')
    return published


def worker_config(root,worker,variant,probe=False,minimum_tick=None):
    root=Path(root).resolve();cfg=load_config(root/'configs/render-pipeline.json')
    versions=load_json(root/'configs/cs2-historical-versions.json')
    for version in versions:version.pop('installed_client_root',None)
    atomic_json(root/'state/versions.json',versions)
    cfg.update(PROFILES[variant],variant_id=variant,output_root=str(root/'outputs'),archive_root=str(root/'clients'),
        versions=str(root/'state/versions.json'),profiles=str(root/'configs/render-profiles.json'),
        hlae_root=str(root/'vendor/hlae-2.153.1'),depot_downloader=str(root/'vendor/DepotDownloader/DepotDownloader.exe'),
        max_batch_raw_bytes=24_000_000_000,max_chunk_seconds=30,
        seek_lead_ticks=512,align_capture_ticks=2,cleanup_failed_native=True,
        pilot_control=dict(root=str(root),limit_bytes=worker['storage_budget_bytes'],headroom_bytes=30_000_000_000))
    cfg.setdefault('minimum_capture_tick',128)
    if probe:cfg['probe_seconds']=10
    else:
        cfg.pop('probe_seconds',None)
        if minimum_tick is not None:cfg['minimum_capture_tick']=minimum_tick
    path=root/'state'/(variant+('-probe' if probe else '')+'.json');atomic_json(path,cfg);return path,cfg


def job_input(root,job):
    root=Path(root).resolve();path=(root/job['input_rel']).resolve()
    if not path.is_relative_to(root/'inputs'):raise ValueError('Input escapes worker package')
    if not path.is_file() or path.stat().st_size!=job['bytes'] or sha256(path)!=job['sha256']:raise ValueError(f'Corrupt/missing DEM: {path}')
    return path


def compact_work(base):
    """Only remove generated intermediates after complete final hash/decode/audit checks."""
    from .render_pipeline import verify_outputs
    base=Path(base).resolve();job=load_json(base/'job.json');result=verify_outputs(job)
    if result['status'] not in ('complete','complete_with_review'):raise ValueError('Cannot compact incomplete output')
    state=load_json(base/'manifest.json');receipts=[]
    for player in state['players']:
        for chunk in player['chunks']:
            paths=[chunk['video']]+[s['video'] for s in chunk.get('pre_loading_cut_sources',[])]
            for value in paths:
                path=Path(value).resolve()
                if not path.is_relative_to(base/'_work') or path.suffix.lower()!='.mp4':raise ValueError('Intermediate path escapes job workspace')
                if path.exists():
                    receipts.append(dict(path=str(path),bytes=path.stat().st_size,sha256=sha256(path)));path.unlink()
    atomic_json(base/'intermediate-cleanup.json',dict(at=now(),reason='Final MP4 hashes, full decode receipts and POV audits passed',deleted=receipts))
    return sum(r['bytes'] for r in receipts)


def provision(root,worker,username=None):
    from .render_pipeline import ensure_client
    import platform,psutil
    if os.name!='nt':raise NeedsInput('needs_windows','Current native renderer requires Windows x64')
    tool=shutil.which('nvidia-smi')
    if not tool:raise NeedsInput('needs_nvidia','This build requires NVIDIA NVENC/NVDEC; no AMD/Intel fallback is registered')
    gpu=subprocess.check_output([tool,'--query-gpu=name,memory.total','--format=csv,noheader'],text=True,encoding='utf-8').strip()
    atomic_json(Path(root)/'state/hardware.json',dict(os=platform.platform(),python=sys.version,gpu=gpu,
        physical_ram_bytes=psutil.virtual_memory().total,free_disk_bytes=shutil.disk_usage(root).free,
        recorded_at=now(),note='Installed capacity and initial free space; not peak resource measurements'))
    for patch in sorted({j['patch'] for j in worker['jobs']}):
        example=next(j for j in worker['jobs'] if j['patch']==patch)
        _,cfg=worker_config(root,worker,example['variant']);source=inspect_source(job_input(root,example))
        v,p,client=route_version(source['header'],cfg)
        ensure_client(dict(client_root=str(client),version=v,profile=p,source=source),cfg,allow_download=True,username=username)


def worker_report(root,worker):
    """Export only final, hash-checked jobs; incomplete jobs remain in the report."""
    from .render_pipeline import verify_outputs
    root=Path(root).resolve();rows=[];tasks=[]
    for receipt in sorted((root/'state').glob('task-*.json')):
        saved=load_json(receipt)
        if saved.get('probe'):continue
        tasks.append(saved)
        if saved.get('status') not in ('complete','complete_with_review'):continue
        base=Path(saved['output']).resolve()
        if not base.is_relative_to(root/'outputs'):raise ValueError('Output escapes worker workspace')
        job=load_json(base/'job.json');verified=verify_outputs(job)
        source=next(j for j in worker['jobs'] if j['job_id']==saved['job_id'])
        for video in verified['files']:
            rows.append(dict(worker_name=worker.get('name',worker['worker_id']),job_id=saved['job_id'],
                variant=saved['variant'],source_demo_sha256=source['sha256'],player=video['player'],
                steamid=str(video['steamid']),video_path=Path(video['path']).relative_to(root).as_posix(),
                sha256=video['sha256'],seconds=video['seconds'],output_fps=job['output_fps'],
                width=job['width'],height=job['height'],label='unlabeled',
                source_match_positive=source['source_positive'],source_match_evidence=source.get('source_evidence',[]),
                verification_status=verified['status'],job_manifest=(base/'manifest.json').relative_to(root).as_posix()))
    (root/'team-manifest.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    report=dict(schema_version=1,created_at=now(),worker_name=worker.get('name'),assigned_tasks=len(worker['jobs']),
        completed_tasks=sum(t.get('status') in ('complete','complete_with_review') for t in tasks),
        videos=len(rows),video_seconds=sum(r['seconds'] for r in rows),tasks=tasks,
        manifest='team-manifest.jsonl',identity_limitation='Source match evidence is not a verified cheating label for any particular POV.')
    atomic_json(root/'team-report.json',report)
    (root/'TEAM-REPORT.md').write_text(f"# Wyniki: {report['worker_name']}\n\nUkończone zadania: {report['completed_tasks']}/{report['assigned_tasks']}. "
        f"MP4: {report['videos']}. Suma czasu filmów: {report['video_seconds']/3600:.2f} h.\n\n"
        "Manifest: team-manifest.jsonl; szczegóły i pomiary: team-report.json.\n\n"
        "Etykiety POV: unlabeled. complete_with_review oznacza konieczność przeglądu flag HUD.\n",encoding='utf-8')
    return report


def execute_worker(root,action,username=None,name=None):
    root=Path(root).resolve();worker=select_worker(root,name);(root/'state').mkdir(exist_ok=True)
    if worker['storage_budget_bytes']>400_000_000_000:raise ValueError('Worker budget may not exceed 400 GB')
    if action=='status':
        value=dict(name=worker.get('name'),tasks=[load_json(p) for p in (root/'state').glob('task-*.json')],worker_alive=False)
        if (root/'state/background.json').exists():
            import psutil
            background=load_json(root/'state/background.json');value['background']=background
            try:value['worker_alive']='pnw.render_team' in psutil.Process(background['pid']).cmdline()
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        return value
    if action=='stop':(root/'STOP.request').touch();return dict(status='stop_requested')
    if action=='initialize':provision(root,worker,username);return dict(status='clients_ready')
    if action=='report':
        with exclusive_lock(root/'state/.worker.lock'):return worker_report(root,worker)
    if action=='resume' and (root/'STOP.request').exists():(root/'STOP.request').unlink()
    if (root/'STOP.request').exists():raise NeedsInput('stopped','Use Resume to explicitly continue')
    from .overnight import awake_system,watch
    with exclusive_lock(root/'state/.worker.lock'),awake_system():
        groups=sorted({j['variant'] for j in worker['jobs']})
        if action in ('run','resume'):
            missing=[v for v in groups if not (root/'state'/('calibrated-'+v+'.json')).exists()]
            if missing:raise NeedsInput('needs_calibration','Run -Action Calibrate first: '+', '.join(missing))
        jobs=worker['jobs'] if action!='calibrate' else [next(j for j in worker['jobs'] if j['variant']==v) for v in groups]
        results=[]
        for entry in jobs:
            path=job_input(root,entry);probe=action=='calibrate'
            minimum_tick=entry.get('full_capture_minimum_tick')
            config_path,cfg=worker_config(root,worker,entry['variant'],probe,minimum_tick)
            if (root/'STOP.request').exists():raise NeedsInput('stopped','Worker stop requested')
            receipt=root/'state'/('task-'+entry['job_id']+('-probe' if probe else '')+'.json')
            prior=load_json(receipt) if receipt.exists() else None
            if prior and prior.get('status') in ('complete','complete_with_review'):
                from .render_pipeline import verify_outputs
                previous_job=load_json(Path(prior['output'])/'job.json')
                if any(previous_job.get(k)!=cfg.get(k) for k in ('width','height','output_fps','native_fps','minimum_capture_tick')):
                    raise NeedsInput('profile_changed','Existing worker result has a different render policy.')
                verify_outputs(previous_job);results.append(prior)
                continue
            atomic_json(receipt,dict(status='running',job=entry,job_id=entry['job_id'],variant=entry['variant'],probe=probe,at=now()))
            # Reuse the same entry point as Render-Demos.ps1, in this process so
            # per-job failures cannot start an independent untracked queue.
            begin=time.monotonic()
            _,_,client=route_version(inspect_source(path)['header'],cfg)
            metrics=watch(root,[sys.executable,'-u','-m','pnw.render_pipeline','run','--config',str(config_path),str(path)],
                root/'state'/('render-'+entry['job_id']+('-probe' if probe else '')+'.log'),client,
                time.monotonic()+4*3600,timeout=4*3600)
            code=metrics['code']
            base=job_path(dict(path=str(path),sha256=entry['sha256']),cfg)
            output=base/'pipeline-result.json'
            success=code==0 and output.exists()
            if success and probe and load_json(output)['status']!='complete':success=False
            row=dict(status='complete' if success else 'needs_attention',job_id=entry['job_id'],variant=entry['variant'],
                source_sha256=entry['sha256'],output=str(base),returncode=code,at=now(),probe=probe)
            row['elapsed_wall_seconds']=time.monotonic()-begin
            row['metrics']=metrics
            if prior:row['previous_attempts']=prior.get('previous_attempts',[])+[{k:v for k,v in prior.items() if k!='previous_attempts'}]
            if output.exists():
                verified=load_json(output)
                if success and verified['status']=='complete_with_review':row['status']='complete_with_review'
                files=verified.get('files',[])
                row.update(output_files=len(files),final_mp4_bytes=sum(Path(f['path']).stat().st_size for f in files))
            atomic_json(receipt,row);results.append(row)
            if not probe:worker_report(root,worker)
            if not success:return results
            if probe:atomic_json(root/'state'/('calibrated-'+entry['variant']+'.json'),dict(row,result=load_json(output)))
            else:compact_work(base)
        if action!='calibrate':worker_report(root,worker)
        return results


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['plan','package','initialize','calibrate','run','resume','status','stop','cleanup','report'])
    ap.add_argument('--benchmark-count',type=int,default=5);ap.add_argument('--output',default=str(ROOT/'team-release'))
    ap.add_argument('--root',default=str(ROOT));ap.add_argument('--steam-user');ap.add_argument('--background',action='store_true')
    ap.add_argument('--name',choices=list(TEAM_NAMES.values()))
    ap.add_argument('--apply',action='store_true');ap.add_argument('--discard-unencoded',action='store_true')
    args=ap.parse_args();root=Path(args.root).resolve()
    if args.background:
        if args.action not in ('run','resume','calibrate'):ap.error('Background supports Run, Resume and Calibrate')
        select_worker(root,args.name)
        # Fail before launching a detached process if this worker is already busy.
        with exclusive_lock(root/'state/.worker.lock'):pass
        (root/'state').mkdir(exist_ok=True);logpath=root/'state'/f'worker-{time.time_ns()}.log'
        with logpath.open('w',encoding='utf-8') as log:
            child=subprocess.Popen([sys.executable,'-u','-m','pnw.render_team',args.action,'--root',str(root),
                *(['--name',args.name] if args.name else [])],cwd=root,
                stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                creationflags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW)
        atomic_json(root/'state/background.json',dict(pid=child.pid,log=str(logpath),name=args.name));print('Worker PID',child.pid);return
    try:
        if args.action in ('plan','package'):
            result=create_plan(args.benchmark_count);out=Path(args.output);out.mkdir(parents=True,exist_ok=True);atomic_json(out/'team-plan.json',result)
            if args.action=='package':result=build_packages(result,out)
            else:result=dict(benchmark_count=result['benchmark_count'],workers=[{k:v for k,v in w.items() if k!='jobs'} for w in result['workers']],deferred=len(result['deferred']))
        elif args.action=='cleanup':
            from .render_cleanup import plan_cleanup,apply_plan,summarize
            result=[]
            for client in sorted(p for p in (root/'clients').glob('*') if p.is_dir()):
                cleanup=plan_cleanup(client,[root/'outputs'],args.discard_unencoded)
                receipt=root/'state'/f'native-cleanup-{client.name}-{time.time_ns()}.json';atomic_json(receipt,cleanup)
                if args.apply:
                    cleaned=apply_plan(cleanup,receipt);result.append({k:v for k,v in cleaned.items() if k!='deleted_relative_paths'})
                else:result.append(summarize(cleanup))
        else:result=execute_worker(root,args.action,args.steam_user,args.name)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if isinstance(result,list) and any(r.get('status')=='needs_attention' for r in result):raise SystemExit(2)
    except NeedsInput as error:print(error.status,str(error));raise SystemExit(2)
    except ValueError as error:print('invalid_plan:',str(error));raise SystemExit(2)


if __name__=='__main__':main()
