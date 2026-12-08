"""DEM -> exact archived CS2 build -> ten player-perspective MP4s.

Run `python -m pnw.render_pipeline --help`. The version registry is explicit:
unknown manifests or untested camera adapters are reported, never guessed.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import psutil

from .acquire import atomic_json, sha256
from .render_jobs import (ROOT, DEFAULT_CONFIG, NeedsInput, absolute, exclusive_lock,
                          load_config, load_json, now, plan, prepare_job,
                          prepare_timelines, validate_client)


def say(message):
    print(f'{now()} {message}', flush=True)


def free_space(path, gib):
    path = Path(path)
    while not path.exists():
        path = path.parent
    if shutil.disk_usage(path).free < gib * 1024**3:
        raise NeedsInput('needs_disk_space', f'At least {gib} GiB free required on {path.anchor}.')


def downloader_command(config, version, client, depot, manifest, username=None):
    command = [config['depot_downloader'], '-app', str(version['steam_app_id']),
               '-depot', str(depot), '-manifest', str(manifest), '-dir', str(client),
               '-os', 'windows', '-osarch', '64', '-validate', '-loginid', '278471903']
    if username:
        command += ['-username', username]
    return command


def ensure_client(row, config, allow_download=False, username=None, background=False):
    client = Path(row['client_root'])
    try:
        return validate_client(client, row['version'], row['profile'], row['source']['header']['map_name'])
    except NeedsInput as error:
        if error.status != 'needs_download':
            raise
        if not allow_download:
            raise NeedsInput('needs_download', 'Build is not installed. Run with --download to fetch its two pinned Steam depots.') from error
    if background:
        raise NeedsInput('needs_login', 'Prepare a missing build in a foreground --download run; Steam authentication may need your input.')
    if not Path(config['depot_downloader']).is_file():
        raise NeedsInput('needs_tool', 'Install DepotDownloader at the configured path.')
    free_space(client, config['download_reserve_gib'])
    client.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(client / '.pnw-render.lock'):
        version = row['version']
        for depot, manifest in [(version['main_depot_id'], version['main_manifest_id']),
                                (version['windows_depot_id'], version['windows_manifest_id'])]:
            command = downloader_command(config, version, client, depot, manifest, username)
            say(f'Downloading/validating depot {depot}, manifest {manifest}. Login stays in your terminal.')
            # Inherit the terminal; passwords/2FA are never stored by this pipeline.
            result = subprocess.run(command, cwd=ROOT)
            if result.returncode:
                raise NeedsInput('download_failed', f'Steam depot {depot} failed; check account access to the historical manifest and rerun.')
        validation = validate_client(client, version, row['profile'], row['source']['header']['map_name'])
        atomic_json(client / 'pnw-install-receipt.json', {'version': version, 'validation': validation, 'completed_at': now()})
        return validation


def prepare_archive(job):
    """Use a write overlay with the real game server; disable the old polling DLL."""
    client = Path(job['client_root'])
    with exclusive_lock(client / '.pnw-render.lock'):
        for proc in psutil.process_iter(['exe']):
            try:
                if proc.info['exe'] and Path(proc.info['exe']).resolve() == client / 'game/bin/win64/cs2.exe':
                    raise NeedsInput('busy', 'The selected archived CS2 client is already running.')
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        overlay = client / 'game/csgo/csdm'
        overlay.mkdir(exist_ok=True)
        (overlay / 'movie').mkdir(exist_ok=True)
        (client / 'game/csgo/cfg').mkdir(exist_ok=True)
        old_proxy = overlay / 'bin/server.dll'
        if old_proxy.exists():
            backup = old_proxy.with_name(f'server.dll.disabled-{time.time_ns()}')
            old_proxy.replace(backup)
        gameinfo = client / 'game/csgo/gameinfo.gi'
        text = gameinfo.read_text(encoding='utf-8')
        if 'Game\tcsgo/csdm' not in text:
            if 'Game\tcsgo' not in text:
                raise NeedsInput('needs_adapter', 'Unsupported gameinfo search-path layout.')
            backup = gameinfo.with_suffix('.gi.before-pnw')
            if not backup.exists():
                shutil.copyfile(gameinfo, backup)
            gameinfo.write_text(text.replace('Game\tcsgo', 'Game\tcsgo/csdm\n\t\t\tGame\tcsgo', 1), encoding='utf-8')


def script(job, name, *arguments):
    env = os.environ.copy()
    env.update(PNW_RENDER_JOB=str(Path(job['base']) / 'job.json'), PYTHONIOENCODING='utf-8')
    log = Path(job['base']) / (f'batch-{time.time_ns()}.log' if name == 'render_full_demo_10pov.py' else name + '.log')
    say(f'{Path(job["base"]).name}: {name} (log: {log.name})')
    with log.open('a', encoding='utf-8') as handle:
        command=[sys.executable, '-u', str(ROOT / 'scripts' / name), *arguments]
        if not job.get('pilot_control'):
            result = subprocess.run(command,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT)
        else:
            check_pilot_control(job)
            result=subprocess.Popen(command,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT)
            try:
                while result.poll() is None:
                    check_pilot_control(job);time.sleep(1)
                check_pilot_control(job)
            except BaseException:
                stop_child_tree(result)
                close_owned_orphans(job)
                raise
    if result.returncode:
        raise RuntimeError(f'{name} failed with code {result.returncode}; inspect {log}')


def check_pilot_control(job):
    control=job.get('pilot_control')
    if not control:return
    if (Path(control['root'])/'STOP.request').exists():
        raise NeedsInput('stopped','Pilot center requested Stop; verified clips are retained.')
    from .xguardian_bounded import directory_bytes
    roots=[Path(control['root']).resolve(),Path(job['client_root'])/'game/csgo/csdm/movie']
    used=sum(directory_bytes(p,volatile=True) for i,p in enumerate(roots) if p.exists() and not any(p.is_relative_to(q) for q in roots[:i]))
    if used>=control['limit_bytes']-control['headroom_bytes']:
        raise NeedsInput('needs_storage_budget',f'Pilot disk guard: {used} bytes used; render stopped with reserved headroom.')


def stop_child_tree(child):
    try:processes=psutil.Process(child.pid).children(recursive=True)+[psutil.Process(child.pid)]
    except psutil.NoSuchProcess:return
    for process in reversed(processes):
        try:process.terminate()
        except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    _,alive=psutil.wait_procs(processes,timeout=5)
    for process in alive:
        try:process.kill()
        except (psutil.NoSuchProcess,psutil.AccessDenied):pass


def encoded_count(base):
    path = Path(base) / 'manifest.json'
    if not path.exists():
        return 0
    return sum(c['status'] == 'encoded' for p in load_json(path)['players'] for c in p['chunks'])


def cleanup_native_job(job,discard_unencoded=False):
    """Only this inactive job's derived captures; never other jobs or original DEMs."""
    from .render_cleanup import plan_cleanup,apply_plan
    plan=plan_cleanup(job['client_root'],[job['base']],discard_unencoded,min_age_seconds=0)
    if not plan['delete_files']:return dict(deleted_files=0,deleted_bytes=0)
    receipt=Path(job['base'])/f'native-cleanup-{time.time_ns()}.json'
    result=apply_plan(plan,receipt)
    return {**{k:v for k,v in result.items() if k!='deleted_relative_paths'},'receipt':str(receipt)}


def close_owned_orphans(job):
    """Only a previous attempt of THIS job; never a normal Steam installation."""
    path = Path(job['base']) / 'manifest.json'
    if not path.exists():
        return
    exe = Path(job['client_root']) / 'game/bin/win64/cs2.exe'
    with exclusive_lock(Path(job['base']) / '.render.lock'), exclusive_lock(Path(job['client_root']) / '.pnw-render.lock'):
        for proc in psutil.process_iter(['exe', 'cmdline']):
            try:
                args = proc.info['cmdline'] or []
                if proc.info['exe'] and Path(proc.info['exe']).resolve() == exe and '-insecure' in args and any(job['demo'].replace('\\', '/').lower() == a.strip('"').replace('\\', '/').lower() for a in args):
                    proc.terminate()
                    proc.wait(timeout=15)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue


def collect(job, config, receipt):
    base = Path(job['base'])
    stalled = 0
    for attempt in range(config['max_attempts']):
        state = load_json(base / 'manifest.json')
        if state['status'] == 'complete':
            return
        before = encoded_count(base)
        receipt.update(status='collecting', attempt=attempt + 1, encoded_chunks=before, updated_at=now())
        atomic_json(base / 'pipeline-state.json', receipt)
        close_owned_orphans(job)
        # Preserve logs before -conclearlog, including attempts that crashed.
        engine = Path(job['client_root']) / 'game/csgo/csdm/console.log'
        if engine.exists():
            shutil.copyfile(engine, base / '_work' / f'engine-before-{time.time_ns()}.log')
        try:
            script(job, 'render_full_demo_10pov.py')
            if load_json(base / 'manifest.json')['status'] == 'complete':
                return
        except RuntimeError as error:
            if job.get('cleanup_failed_native',True):
                try:receipt['native_cleanup']=cleanup_native_job(job,discard_unencoded=True)
                except Exception as cleanup_error:receipt['native_cleanup_error']=str(cleanup_error)
            if isinstance(error,NeedsInput) and error.status in ('stopped','needs_storage_budget'):raise
            after = encoded_count(base)
            receipt.setdefault('retries', []).append({'at': now(), 'before': before, 'after': after, 'error': str(error)})
            stalled = stalled + 1 if after == before else 0
            if stalled >= config['max_stalled_attempts']:
                raise NeedsInput('needs_review', 'Rendering repeatedly failed without new verified clips; inspect the batch logs.') from error
            say(f'Resuming verified checkpoint ({after} encoded clips).')
            time.sleep(2)
    raise NeedsInput('needs_review', 'Render attempt limit reached; rerun after inspecting the saved logs.')


def clean_loading(job):
    base = Path(job['base'])
    for _ in range(20):
        script(job, 'scan_loading_intros.py')
        rows = load_json(base / '_work/loading-session-trims.json')['candidates']
        unresolved = [r for r in rows if r['loading_detected'] and r['trim_leading_frames'] is None]
        if not unresolved:
            break
        with exclusive_lock(base / '.render.lock'):
            state = load_json(base / 'manifest.json')
            for row in unresolved:
                player = next(p for p in state['players'] if p['number'] == row['player'])
                chunk = next(c for c in player['chunks'] if c['number'] == row['chunk'])
                if chunk['validation']['seconds'] > 30 or len(player['chunks']) < 2:
                    raise NeedsInput('needs_review', 'Loading did not clear; keep source clips and inspect the loading-cleanup log.')
                player.setdefault('excluded_loading_chunks', []).append(dict(chunk, exclusion_reason='Entire short capture contains the loading logo.'))
                player['chunks'].remove(chunk)
                player['status'] = 'needs_rebuild'
                audit_path = base / 'pov-audit.json'
                if audit_path.exists():
                    audit = load_json(audit_path)
                    audit['chunks'].pop(f"p{player['number']:02d}_{chunk['number']:04d}", None)
                    atomic_json(audit_path, audit)
            state['status'] = 'postprocessing_loading_cuts'
            atomic_json(base / 'manifest.json', state)
    else:
        raise NeedsInput('needs_review', 'Too many loading-only captures; originals are preserved.')
    script(job, 'apply_loading_trims.py')
    script(job, 'render_full_demo_10pov.py')  # Rebuilds encoded clips, without launching CS2.


def verify_outputs(job, deep=False):
    base = Path(job['base'])
    state = load_json(base / 'manifest.json')
    if state['source_demo_sha256'] != job['source_demo_sha256'] or sha256(job['demo']) != job['source_demo_sha256']:
        raise NeedsInput('corrupt_input', 'Source DEM checksum mismatch.')
    if sha256(job['source_demo']) != job['source_demo_sha256']:
        raise NeedsInput('input_changed', 'Original input changed since this job was created.')
    if state['output_fps'] != job.get('output_fps',30) or len(state['players']) != 10 or state['status'] != 'complete':
        raise NeedsInput('incomplete', 'The ten outputs for the requested profile are incomplete.')
    if state.get('resolution',[1280,720]) != [job.get('width',1280),job.get('height',720)]:
        raise NeedsInput('incomplete','Output resolution differs from the requested profile.')
    if len({p['steamid'] for p in state['players']}) != 10:
        raise NeedsInput('invalid_identity', 'Player identities are not unique.')
    files = []
    for player in state['players']:
        path = Path(player['output'])
        qc = player.get('validation', {})
        if not path.resolve().is_relative_to(base.resolve()) or not path.is_file():
            raise NeedsInput('incomplete', f'Missing output: {path}')
        if player['status'] != 'complete' or not qc.get('full_decode_ok') or sha256(path) != qc.get('sha256'):
            raise NeedsInput('corrupt_output', f'Output hash or decode receipt mismatch: {path}')
        if deep:
            sys.path.insert(0, str(ROOT / 'scripts'))
            from validate_video_gpu import validate_video_gpu
            validate_video_gpu(path,qc['decoded_frames'],fps=job['output_fps'],width=job.get('width',1280),height=job.get('height',720))
        files.append({'player': player['number'], 'steamid': player['steamid'], 'path': str(path),
                      'sha256': qc['sha256'], 'seconds': qc['seconds']})
    audit_path = base / 'pov-audit.json'
    if not audit_path.exists():
        raise NeedsInput('incomplete_audit', 'POV consistency sampling has not run.')
    audit = load_json(audit_path)
    expected = {f"p{p['number']:02d}_{c['number']:04d}" for p in state['players'] for c in p['chunks']}
    if not expected.issubset(audit['chunks']):
        raise NeedsInput('incomplete_audit', 'POV sampling does not cover every retained clip.')
    flagged = [key for key in expected if audit['chunks'][key]['needs_review']]
    return {'status': 'complete_with_review' if flagged else 'complete', 'output_fps':job.get('output_fps',30),
            'files': files, 'pov_review_flags': sorted(flagged),
            'pov_audit_limitation': 'HUD consistency is a heuristic, not independent OCR identification.',
            'verified_at': now()}


def execute(row, config, args):
    base = Path(row['output'])
    base.mkdir(parents=True, exist_ok=True)
    receipt = {'status': 'preparing', 'input': row['input'], 'started_at': now()}
    job=None
    with exclusive_lock(base / '.pipeline.lock'):
        try:
            check_pilot_control(dict(row,pilot_control=config.get('pilot_control')))
            job = prepare_job(row, config)
            check_pilot_control(job)
            completed = base / 'pipeline-result.json'
            if completed.exists() and load_json(completed)['status'] in ('complete', 'complete_with_review'):
                result = verify_outputs(job)
                receipt.update(status=result['status'], encoded_chunks=encoded_count(base), updated_at=now())
                atomic_json(base / 'pipeline-state.json', receipt)
                say(f'Already complete and hashes verified: {base}')
                return result
            free_space(base, config['minimum_free_gib'])
            prepare_timelines(job)
            script(job, 'render_full_demo_10pov.py', '--plan')
            if args.prepare_only:
                if args.download:
                    ensure_client(row, config, True, args.steam_user, args.detached)
                from .csdm_export import write_player_configs
                write_player_configs(job)
                receipt.update(status='prepared', updated_at=now())
                atomic_json(base / 'pipeline-state.json', receipt)
                return receipt
            if (job['profile']['adapter'] == 'dec2023_spectator_bridge'
                    and not (ROOT / 'scripts/native_spectator_bridge.py').is_file()):
                raise NeedsInput('needs_adapter', 'The December 2023 ten-POV capture requires the local lab camera adapter. For a compatible CS:DM demo use scripts/Render-Clip.ps1.')
            row['client_validation'] = ensure_client(row, config, args.download, args.steam_user, args.detached)
            for name in ('HLAE.exe', 'x64/AfxHookSource2.dll'):
                if not (Path(config['hlae_root']) / name).is_file():
                    raise NeedsInput('needs_tool', f'Missing HLAE component: {name}')
            if not absolute(row['profile']['loading_reference']).is_file():
                raise NeedsInput('needs_adapter', 'Missing loading-logo reference for the selected build.')
            free_space(job['client_root'], config['minimum_free_gib'])
            close_owned_orphans(job)
            prepare_archive(job)
            collect(job, config, receipt)
            receipt.update(status='cleaning_loading', updated_at=now())
            atomic_json(base / 'pipeline-state.json', receipt)
            clean_loading(job)
            script(job, 'audit_rendered_pov.py')
            script(job, 'report_collection_times.py')
            result = verify_outputs(job)
            try:receipt['native_cleanup']=cleanup_native_job(job)
            except Exception as cleanup_error:receipt['native_cleanup_error']=str(cleanup_error)
            atomic_json(completed, result)
            receipt.update(status=result['status'], encoded_chunks=encoded_count(base), updated_at=now())
            atomic_json(base / 'pipeline-state.json', receipt)
            text = (f"Gotowe: 10 MP4, {job.get('width',1280)}x{job.get('height',720)}, {job['output_fps']} FPS. Martwe/rozĹ‚Ä…czone fragmenty pominiÄ™te.\n"
                    'Czas filmu a czas zebrania klatek: collection-times.md\n')
            if result['pov_review_flags']:
                text += f"Do obejrzenia {len(result['pov_review_flags'])} flag heurystyki HUD: pov-audit.json (filmy zapisane i zdekodowane).\n"
            (base / 'GOTOWE.txt').write_text(text, encoding='utf-8')
            say(f'{result["status"]}: {base}')
            return result
        except Exception as error:
            if job and job.get('cleanup_failed_native',True):
                try:receipt['native_cleanup']=cleanup_native_job(job,discard_unencoded=True)
                except Exception as cleanup_error:receipt['native_cleanup_error']=str(cleanup_error)
            receipt.update(status=getattr(error, 'status', 'failed'), error=str(error), updated_at=now())
            atomic_json(base / 'pipeline-state.json', receipt)
            raise


def detach(args, config):
    root = Path(config['output_root'])
    root.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, '-u', '-m', 'pnw.render_pipeline', 'run', '--config', str(Path(args.config).resolve()), '--detached']
    if args.download:
        command.append('--download')
    if args.prepare_only:
        command.append('--prepare-only')
    if args.probe_seconds:
        command += ['--probe-seconds', str(args.probe_seconds)]
    for flag in ('resolution', 'fps'):
        value = getattr(args, flag)
        if value is not None:
            command += ['--' + flag, str(value)]
    if args.steam_user:
        command += ['--steam-user', args.steam_user]
    command += [str(Path(p).resolve()) for p in args.inputs]
    options = {'cwd': ROOT, 'stdin': subprocess.DEVNULL}
    if os.name == 'nt':
        options['creationflags'] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | 0x01000000
    else:
        options['start_new_session'] = True
    logpath = root / f'pipeline-{time.time_ns()}.log'
    with logpath.open('w', encoding='utf-8') as log:
        try:
            child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, **options)
        except PermissionError:
            options['creationflags'] &= ~0x01000000
            child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, **options)
    atomic_json(root / 'background-job.json', {'pid': child.pid, 'log': str(logpath), 'started_at': now()})
    say(f'Background pipeline started (PID {child.pid}). Status/log: {logpath}')


def status(config):
    rows = []
    root = Path(config['output_root'])
    for base in sorted(p for p in root.glob('*') if p.is_dir()):
        item = {'output': str(base)}
        path = base / 'pipeline-state.json'
        if path.exists():
            item.update(load_json(path))
        manifest = base / 'manifest.json'
        if manifest.exists():
            state = load_json(manifest)
            item.update(encoded_chunks=encoded_count(base),
                        total_chunks=sum(len(p['chunks']) for p in state['players']),
                        complete_players=sum(p['status'] == 'complete' for p in state['players']))
        rows.append(item)
    print(json.dumps(rows, ensure_ascii=False, indent=2))


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run', 'status', 'verify'))
    parser.add_argument('inputs', nargs='*', help='Local .dem files or folders (recursive).')
    parser.add_argument('--config', default=str(DEFAULT_CONFIG))
    parser.add_argument('--download', action='store_true', help='Fetch missing pinned Steam depots in the foreground.')
    parser.add_argument('--steam-user', help='DepotDownloader user name; password/2FA stay interactive, never in this config.')
    parser.add_argument('--background', action='store_true', help='Detach queue from the chat/terminal, reusing installed builds.')
    parser.add_argument('--detached', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--prepare-only', action='store_true', help='Parse and save the ten-player plan without launching CS2.')
    parser.add_argument('--deep', action='store_true', help='Also decode every output again during verify.')
    parser.add_argument('--probe-seconds', type=int, choices=range(10,46), metavar='10..45',
                        help='Test each of ten POVs on a short interval, in a separate __probe output folder.')
    parser.add_argument('--resolution', choices=('1280x720', '1920x1080'))
    parser.add_argument('--fps', type=int, choices=(30, 60), help='Output frames per second.')
    args = parser.parse_intermixed_args(argv)
    if (args.resolution or args.fps) and args.action not in ('plan', 'run'):
        parser.error('Recording settings apply to plan and run.')
    config = load_config(args.config)
    if args.resolution:
        config['width'], config['height'] = map(int, args.resolution.split('x'))
    if args.fps:
        config['output_fps'] = args.fps
        config['native_fps'] = 32 if args.fps == 30 else 64
    if args.resolution or args.fps:
        config['variant_id'] = True
    if args.probe_seconds:
        config['probe_seconds'] = args.probe_seconds
    if args.action == 'status':
        status(config)
        return 0
    if not args.inputs:
        parser.error('Provide at least one DEM/input directory (or output directory for verify).')
    if args.action == 'verify':
        results = [verify_outputs(load_json(Path(p) / 'job.json'), args.deep) for p in args.inputs]
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    if args.background:
        if args.action != 'run':
            parser.error('--background applies to run.')
        detach(args, config)
        return 0
    report = plan(args.inputs, config)
    root = Path(config['output_root'])
    if args.action == 'plan':
        atomic_json(root / 'plan.json', report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if all(r['status'] in ('ready', 'needs_download') for r in report['demos']) else 2
    failed = 0
    with exclusive_lock(root / '.queue.lock'):
        atomic_json(root / 'plan.json', report)
        for row in report['demos']:
            if row['status'] not in ('ready', 'needs_download'):
                failed += 1
                say(f'{row["status"]}: {row["input"]}: {row["message"]}')
                continue
            try:
                execute(row, config, args)
            except Exception as error:
                failed += 1
                say(f'{getattr(error, "status", "failed")}: {row["input"]}: {error}')
                if getattr(error,'status',None) in ('stopped','needs_storage_budget'):break
    return 2 if failed else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except NeedsInput as error:
        say(f'{error.status}: {error}')
        raise SystemExit(2)
