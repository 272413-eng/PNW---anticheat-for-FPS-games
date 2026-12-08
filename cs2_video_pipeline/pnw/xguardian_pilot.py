"""One entry point: <=10 GB complete DEMs with source-positive evidence, then native MP4."""
import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
from .acquire import atomic_json
from .render_jobs import ROOT,absolute,exclusive_lock,load_config as render_config,now
from .xguardian_bounded import run as acquire,directory_bytes,validate_config
from .xguardian_collection import database
from .xguardian_selection import Selection,load_evidence

DEFAULT=ROOT/'configs/xguardian-pilot.json'


def settings(path=DEFAULT):
    config=json.loads(Path(path).read_text(encoding='utf-8'));root=absolute(config['root'])
    if os.name=='nt' and root.drive.upper()!='C:':raise ValueError('Pilot must remain on C:')
    config['root']=str(root)
    if not 0<config['minimum_demo_bytes']<=config['maximum_demo_bytes']<=10_000_000_000:raise ValueError('DEM maximum is 10 GB')
    if config['total_storage_guard_bytes']>300_000_000_000:raise ValueError('Overall storage guard exceeds 300 GB')
    acq=json.loads(absolute(config['acquisition_config']).read_text(encoding='utf-8'));validate_config(acq)
    if not Path(acq['root']).resolve().is_relative_to(root):raise ValueError('Acquisition must stay inside pilot root')
    config['_acquisition']=acq;return config


def selection(config):
    return Selection(config['_acquisition']['root'],load_evidence(config['annotation_inputs']),
        config['maximum_demo_bytes'],config['minimum_demo_bytes'],config['positive_reserve_bytes'])


def state(config,stage,**values):
    result=dict(stage=stage,updated_at=now(),pid=os.getpid(),**values)
    atomic_json(Path(config['root'])/'pilot-state.json',result);return result


def generated_render_config(config):
    root=Path(config['root']);values=render_config(absolute(config['render_config']))
    values.update(output_root=str(root/'videos'),pilot_control=dict(root=str(root),
        limit_bytes=config['total_storage_guard_bytes'],headroom_bytes=config['render_headroom_bytes']))
    path=root/'render-config.json';atomic_json(path,values);return path


def sample_state(config,persist=False):
    root=Path(config['_acquisition']['root'])
    if not (root/'inventory.sqlite').exists():return dict(sample_ready=False,unique_demos=0,demo_bytes=0,positive_matches=0)
    db=database(root)
    try:return selection(config).summary(db,persist)
    finally:db.close()


def render_command(config,action='Run',probe_seconds=None,prepare_only=False,deep=False):
    # Call the user's existing entry point in a child PowerShell. The center itself
    # owns background execution, so the render child remains supervised.
    command=['powershell.exe','-NoProfile','-File',str(ROOT/'scripts/Render-Demos.ps1'),
        '-Action',action,'-InputPath',str(Path(config['_acquisition']['root'])/'demos'),
        '-Config',str(generated_render_config(config))]
    if probe_seconds:command+=['-ProbeSeconds',str(probe_seconds)]
    if prepare_only:command+=['-PrepareOnly']
    if deep:command+=['-Deep']
    return command


def write_dataset_manifest(config):
    root=Path(config['root']);source=Path(config['_acquisition']['root'])/'manifest.jsonl'
    rows=[]
    if source.exists():
        for line in source.read_text(encoding='utf-8').splitlines():
            record=json.loads(line)
            record['render_status']='not_prepared'
            # Link by immutable DEM SHA, not player names or a directory substring.
            for jobpath in (root/'videos').glob('*/job.json'):
                job=json.loads(jobpath.read_text(encoding='utf-8'))
                if job['source_demo_sha256']==record['demo_sha256']:
                    result=jobpath.parent/'pipeline-result.json';receipt=jobpath.parent/'pipeline-state.json'
                    r=json.loads(result.read_text(encoding='utf-8')) if result.exists() else json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {}
                    record.update(render_status=r.get('status','prepared'),render_job=str(jobpath),
                        video_outputs=r.get('files',[]),render_probe_seconds=job.get('probe_seconds'))
            rows.append(record)
    temporary=root/'dataset-manifest.jsonl.tmp'
    with temporary.open('w',encoding='utf-8') as f:
        for record in rows:f.write(json.dumps(record,ensure_ascii=False)+'\n')
    temporary.replace(root/'dataset-manifest.jsonl')


def plan(config):
    sample=sample_state(config)
    result=dict(root=config['root'],sample=sample,maximum_dem_gb=config['maximum_demo_bytes']/1e9,
        minimum_dem_gb=config['minimum_demo_bytes']/1e9,maximum_compressed_source_gb=config['_acquisition']['max_source_bytes']/1e9,
        acquisition_disk_cap_gb=config['_acquisition']['disk_limit_bytes']/1e9,
        total_storage_guard_gb=config['total_storage_guard_bytes']/1e9,
        renderer=str(ROOT/'scripts/Render-Demos.ps1'),renderer_povs_per_demo=10,
        positive_matches_in_verified_tables=None,render_readiness=[])
    try:
        result['positive_matches_in_verified_tables'] = len(load_evidence(config['annotation_inputs']))
    except FileNotFoundError:
        result['annotation_status'] = 'needs_annotations'
        result['annotation_setup'] = 'python -m pnw discover, then python -m pnw.remotezip index, then python -m scripts.profile_xguardian'
    inventory=Path(config['_acquisition']['root'])/'inventory.sqlite'
    if inventory.exists():
        from .render_jobs import route_version,validate_client,NeedsInput
        config_render=render_config(absolute(config['render_config']))
        db=database(inventory.parent)
        try:records=[json.loads(row[0]) for row in db.execute('SELECT record FROM demos')]
        finally:db.close()
        for record in records:
            row=dict(demo=record['demo_path'],patch=record['patch_version'],map=record['header'].get('map_name'))
            try:
                v,p,client=route_version(record['header'],config_render);validate_client(client,v,p,row['map']);row['status']='ready'
            except NeedsInput as error:row.update(status=error.status,message=str(error))
            result['render_readiness'].append(row)
    return result


def run(config,action='run',probe_seconds=None,prepare_only=False):
    root=Path(config['root']);root.mkdir(parents=True,exist_ok=True)
    with exclusive_lock(root/'.pilot.lock'):
        if (root/'STOP.request').exists():
            if action!='resume':raise RuntimeError('Stop requested; use Resume explicitly')
            (root/'STOP.request').unlink()
        if action in ('run','resume','fetch'):
            state(config,'fetching',message='Collecting complete DEMs; positive evidence is required before rendering.')
            result=acquire(config['_acquisition'],resume=action=='resume',selection=selection(config))
            write_dataset_manifest(config)
            sample=sample_state(config,True)
            if not sample['sample_ready']:
                return state(config,'stopped' if result['status']=='stopped' else 'sample_incomplete',acquisition=result,sample=sample,
                    message='No successful sample claim: size and at least one source-positive match must both pass.')
            if action=='fetch':return state(config,'sample_ready',sample=sample)
        sample=sample_state(config,True)
        if not sample['sample_ready']:
            return state(config,'needs_sample',sample=sample,message='Rendering is gated by the size and cheating-evidence checks.')
        state(config,'rendering',sample=sample)
        command=render_command(config,probe_seconds=probe_seconds,prepare_only=prepare_only)
        atomic_json(root/'render-invocation.json',dict(command=command,at=now(),background_owned_by_center=True))
        code=subprocess.call(command,cwd=ROOT)
        write_dataset_manifest(config)
        return state(config,'render_complete' if code==0 and not prepare_only else 'render_prepared' if code==0 else 'render_needs_attention',
            sample=sample,render_exit_code=code,probe_seconds=probe_seconds,
            message='Probe outputs are short tests, not full-match exports.' if probe_seconds else None)


def status(config):
    root=Path(config['root']);result=dict(root=str(root),directory_bytes=directory_bytes(root) if root.exists() else 0,
        sample=sample_state(config))
    for key,path in [('pilot',root/'pilot-state.json'),('acquisition',Path(config['_acquisition']['root'])/'job.json')]:
        if path.exists():result[key]=json.loads(path.read_text(encoding='utf-8'))
    result['renders']=[json.loads(p.read_text(encoding='utf-8')) for p in (root/'videos').glob('*/pipeline-state.json')]
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','run','resume','fetch','render','status','stop','verify'])
    parser.add_argument('--config',default=str(DEFAULT));parser.add_argument('--background',action='store_true')
    parser.add_argument('--probe-seconds',type=int,choices=range(10,46));parser.add_argument('--prepare-only',action='store_true')
    args=parser.parse_args();config=settings(args.config);root=Path(config['root'])
    if args.background:
        if args.action not in ('run','resume','fetch','render'):parser.error('Background requires a working action')
        root.mkdir(parents=True,exist_ok=True)
        with exclusive_lock(root/'.launch.lock'):
            import psutil
            old=root/'background-job.json'
            if old.exists():
                previous=json.loads(old.read_text(encoding='utf-8'))
                try:
                    process=psutil.Process(previous['pid'])
                    if 'pnw.xguardian_pilot' in process.cmdline():
                        print(json.dumps(dict(status='already_running',**previous)));return
                except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            command=[sys.executable,'-u','-m','pnw.xguardian_pilot',args.action,'--config',str(Path(args.config).resolve())]
            if args.probe_seconds:command+=['--probe-seconds',str(args.probe_seconds)]
            if args.prepare_only:command+=['--prepare-only']
            logpath=root/f'pilot-{time.time_ns()}.log'
            with logpath.open('w',encoding='utf-8') as log:
                child=subprocess.Popen(command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW)
            atomic_json(root/'background-job.json',dict(pid=child.pid,log=str(logpath),started_at=now()))
        print(json.dumps(dict(pid=child.pid,log=str(logpath))));return
    if args.action=='plan':result=plan(config)
    elif args.action=='status':result=status(config)
    elif args.action=='stop':
        for target in [root,Path(config['_acquisition']['root'])]:target.mkdir(parents=True,exist_ok=True);(target/'STOP.request').touch()
        result=dict(status='stop_requested')
    elif args.action=='verify':
        from .render_pipeline import verify_outputs
        from .render_jobs import load_json
        sample=sample_state(config)
        rendered=[verify_outputs(load_json(p)) for p in (root/'videos').glob('*/job.json')]
        result=dict(stage='needs_sample' if not sample['sample_ready'] else 'not_rendered' if not rendered else 'verified',sample=sample,renders=rendered)
        write_dataset_manifest(config)
    else:
        root.mkdir(parents=True,exist_ok=True)
        logging.basicConfig(level=logging.INFO,handlers=[logging.StreamHandler(),logging.FileHandler(root/'pilot.log',encoding='utf-8')])
        try:result=run(config,args.action,args.probe_seconds,args.prepare_only)
        except Exception as error:
            result=state(config,'failed',error=str(error));logging.exception('Pilot failed')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result.get('stage') in ('sample_incomplete','needs_sample','not_rendered','render_needs_attention','failed','stopped'):raise SystemExit(2)


if __name__=='__main__':main()
