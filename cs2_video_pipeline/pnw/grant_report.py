"""Export completed native renders, evidence and measured resource costs.

This reads completed receipts only. It does not start a game or assign a source
match's cheating label to an individual player's video.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
import copy
import zipfile
import shutil

import psutil
from jsonschema import Draft202012Validator

from .acquire import atomic_json, sha256
from .core import normalize_label, write_jsonl
from .render_jobs import ROOT, load_json, now, exclusive_lock, NeedsInput

DEFAULT = ROOT / 'data/grant-comparison'


def clean_comparisons(rows):
    groups={}
    for row in rows:
        if row['renderer_settings'].get('probe_seconds'):
            groups.setdefault((row['raw_sha256'],row['player_id_pseudo'],row['renderer_settings']['probe_seconds']),[]).append(row)
    return [r for group in groups.values() if len(group)==4 and {r['renderer_settings']['variant'] for r in group}=={'720p30','720p60','1080p30','1080p60'}
            and all(r['renderer_settings'].get('software_qc',{}).get('ok') is True for r in group) for r in group]


def record(job, state, player, source, verified):
    fps = state['output_fps']
    duration = player['validation']['decoded_frames'] / fps
    match = source['original_filename'].split('_de_')[0]
    pseudo = hashlib.sha256(('steam:' + player['steamid']).encode()).hexdigest()
    variant = f"{state['resolution'][1]}p{fps}"
    segments = [dict(output_start_frame=c['output_start_frame'],
                     output_end_frame_exclusive=c['output_end_frame_exclusive'],
                     requested_start_tick=c['start_tick'], requested_end_tick=c['end_tick'],
                     trim_leading_output_frames=c.get('trim_leading_output_frames', 0),
                     retained_source_start_tick_estimate=c.get('retained_source_start_tick_estimate', c['start_tick']))
                for c in player['chunks']]
    annotation = dict(label='unlabeled', match_presence_evidence=source['source_evidence'],
                      reason='Exact source player to rendered POV identity join is not verified')
    sidecars=[dict(path=str(Path(job['base']) / name),sha256=sha256(Path(job['base']) / name))
              for name in ('job.json','manifest.json','players.json','pov-audit.json')]
    sidecars.extend(source.get('event_sidecars',[]))
    return dict(schema_version='0.2.0',
        clip_id=hashlib.sha256((job['source_demo_sha256'] + ':' + pseudo + ':' + variant + ':' + str(job.get('probe_seconds'))).encode()).hexdigest()[:24],
        source='xguardian', source_record_id=match, source_url='https://zenodo.org/records/17838584',
        source_revision=None, retrieved_at=None, game='CS2', game_build=job['header']['patch_version'],
        match_id=match, player_id_pseudo=pseudo, player_identity_scope='steam', session_id=match,
        map=job['header']['map_name'], perspective='first_person',
        license_ref='https://zenodo.org/records/17845614', usage_status='research_review_required',
        raw_path=job['source_demo'], raw_sha256=job['source_demo_sha256'],
        video_path=verified['path'], video_sha256=verified['sha256'],
        start_seconds=0, end_seconds=duration, duration_seconds=duration,
        start_tick=None, end_tick=None, tick_rate=64, native_fps=state['native_fps'], output_fps=fps,
        width=state['resolution'][0], height=state['resolution'][1], processing_version='grant-native-1',
        transformations=['native_cs2_startmovie', {'alive_intervals_concatenated':True,'minimum_capture_tick':state.get('minimum_capture_tick',128)},
                         'fps_drop_no_interpolation', 'h264_nvenc_cbr_aac', {'source_segments': segments}],
        events=[], alignment_status='scheduled_ticks_not_independently_verified',
        source_sidecars=sidecars,
        training_eligibility='review_required_identity_and_tick_alignment',
        renderer_settings=dict(variant=variant, probe_seconds=job.get('probe_seconds'),
            video_bitrate_kbps=job.get('video_bitrate_kbps'), source_positive_match=source['source_positive'],
            camera_adapter=job['profile']['adapter'], xray=False, desktop_capture=False,
            hlae_version=job['version'].get('hlae_version'), client_sha256=job['profile']['client_sha256']),
        group_id=job['source_demo_sha256'][:20], split='pilot', **normalize_label(annotation))


def export(root=DEFAULT):
    root=Path(root).resolve()
    deadline=time.monotonic()+60
    while True:
        try:
            with exclusive_lock(root/'.report.lock'):
                return _export(root)
        except NeedsInput as error:
            if error.status!='busy' or time.monotonic()>=deadline:raise
            time.sleep(.5)


def _export(root):
    from .render_pipeline import verify_outputs
    root = Path(root).resolve()
    selection = load_json(root / 'source-selection.json')
    sources = {s['sha256']: s for s in selection['sources']}
    parsed=ROOT/'data/docker-pipeline-check/parsed'
    if (parsed/'parse-report.json').exists():
        original_events=load_json(parsed/'parse-report.json')
        source=sources.get(original_events['raw_sha256'])
        if source:
            source['event_sidecars']=[]
            for item in original_events['files']:
                path=parsed/Path(item['path']).name
                if sha256(path)!=item['sha256']:raise ValueError('Original event sidecar changed')
                source['event_sidecars'].append(dict(path=str(path),sha256=item['sha256'],role='unaligned_original_demo_events'))
    result_path=root/'results.json'
    results = load_json(result_path) if result_path.exists() else []
    state_path=root/'state.json'
    if state_path.exists() and (not result_path.exists() or state_path.stat().st_mtime_ns>result_path.stat().st_mtime_ns):
        # A resumed queue's live snapshot supersedes failed attempts in an older
        # results file; a newly completed result file supersedes the prior snapshot.
        live=load_json(state_path)
        results=live.get('results',results)
    validator = Draft202012Validator(load_json(ROOT / 'configs/manifest.schema.json'))
    rows, costs, rejected = [], [], []
    for result in results:
        if result['status'] not in ('complete', 'complete_with_review'):
            rejected.append(dict(task=result['task'], status=result['status']))
            continue
        try:
            base = Path(result['output'])
            if not base.resolve().is_relative_to(root):
                raise ValueError('Result outside this collection')
            job, state = load_json(base / 'job.json'), load_json(base / 'manifest.json')
            checked = verify_outputs(job)
            source = sources[job['source_demo_sha256']]
            files = {f['player']: f for f in checked['files']}
            group = [record(job, state, player, source, files[player['number']]) for player in state['players']]
            for row in group:
                validator.validate(row)
            rows.extend(group)
            seconds = sum(row['duration_seconds'] for row in group)
            size = sum(Path(row['video_path']).stat().st_size for row in group)
            metrics = result['metrics']
            costs.append(dict(task=result['task'], variant=result['variant'],
                kind='sample' if result['probe_seconds'] else 'full_alive_povs',
                videos=len(group), video_seconds=seconds, mp4_bytes=size, **metrics,
                wall_seconds_per_video_minute=metrics['wall_seconds'] * 60 / seconds,
                output_gb_per_video_hour=size / seconds * 3600 / 1e9))
        except (ValueError, OSError, KeyError, RuntimeError) as error:
            rejected.append(dict(task=result['task'], status='manifest_rejected', reason=str(error)))
    if len({r['clip_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate clip IDs')
    qc_root=ROOT/'data/docker-pipeline-check'
    software_qc={}
    if (qc_root/'all-video-qc.json').exists() and (qc_root/'all-video-qc-context.json').exists():
        checks=load_json(qc_root/'all-video-qc.json');context=load_json(qc_root/'all-video-qc-context.json')
        if len(checks)==len(context['inputs']):
            software_qc={c['clip_id']:c for c in checks}
            for row in rows:
                check=software_qc.get(row['clip_id'])
                if check and context['inputs'].get(row['clip_id'])==row['video_sha256']:
                    row['renderer_settings']['software_qc']=check
                    row['source_sidecars'] += [dict(path=str(qc_root/name),sha256=sha256(qc_root/name),role='independent_software_decode_and_quality_heuristics') for name in ('all-video-qc.json','all-video-qc-context.json')]
                    if not check['ok']:row['training_eligibility']='review_required_static_sequence_identity_and_tick_alignment'
    write_jsonl(root / 'manifest.jsonl', rows)
    clean=clean_comparisons(rows)
    write_jsonl(root/'comparison-clean-manifest.jsonl',clean)
    summary = dict(created_at=now(), videos=len(rows), video_seconds=sum(r['duration_seconds'] for r in rows),
        positive_source_matches=sorted({r['match_id'] for r in rows if r['renderer_settings']['source_positive_match']}),
        labels=dict(unlabeled=len(rows)), costs=costs, rejected=rejected,
        software_qc_checked_clips=sum('software_qc' in r['renderer_settings'] for r in rows),
        clean_comparison_videos=len(clean),
        software_quality_review=[dict(clip_id=r['clip_id'],variant=r['renderer_settings']['variant'],errors=r['renderer_settings']['software_qc']['errors']) for r in rows if r['renderer_settings'].get('software_qc',{}).get('ok') is False],
        note='Completed receipts, hashes and schema verified. Full decode performed by renderer. All POV labels remain unlabeled; match-positive evidence is preserved separately.')
    atomic_json(root / 'report.json', summary)
    comparisons={}
    for row in rows:
        if not row['renderer_settings']['probe_seconds']:continue
        key=row['raw_sha256'][:12]+':'+row['player_id_pseudo']
        comparisons.setdefault(key,[]).append(row)
    matrix=[]
    for key,group in sorted(comparisons.items()):
        windows=[[(s['requested_start_tick'],s['requested_end_tick']) for s in r['transformations'][-1]['source_segments']] for r in group]
        matrix.append(dict(source_and_player=key,profiles=len(group),four_profiles_present=len(group)==4,
            requested_tick_windows_equal=all(w==windows[0] for w in windows),
            output_durations_equal=max(r['duration_seconds'] for r in group)-min(r['duration_seconds'] for r in group)<1e-6,
            clips=[dict(variant=r['renderer_settings']['variant'],clip_id=r['clip_id'],video_path=r['video_path'],duration_seconds=r['duration_seconds']) for r in group]))
    atomic_json(root/'comparison-matrix.json',dict(created_at=now(),players=matrix,
        limitation='Equal requested tick windows and durations do not independently prove frame-to-event synchronization.'))
    lines = ['# Wyniki renderowania do grantu', '', 'Stan: ' + summary['created_at'], '',
             f"Zwalidowane: {len(rows)} MP4, {summary['video_seconds']/60:.2f} minut obrazu (suma perspektyw i wariantów).", '',
             '| Zadanie | MP4 | Minuty obrazu | Czas zadania min | RSS GB | GPU MiB | Dysk roboczy max GB | MP4 GB |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for c in costs:
        lines.append(f"| {c['task']} | {c['videos']} | {c['video_seconds']/60:.2f} | {c['wall_seconds']/60:.2f} | {c.get('peak_rss_sum_bytes',0)/1e9:.2f} | {c.get('peak_device_gpu_mib',0)} | {c.get('peak_managed_bytes',0)/1e9:.2f} | {c['mp4_bytes']/1e9:.3f} |")
    lines += ['', 'Czas zadania obejmuje uruchamianie gry, seek, zbieranie klatek, kodowanie i kontrolę w danym uruchomieniu. Wznowienie może korzystać z checkpointu; nie jest to automatycznie suma kosztów wcześniejszych przerwanych uruchomień. Krótkie próbki mają duży udział kosztów stałych; nie ekstrapolować ich bezpośrednio na cały zbiór.', '',
        'Dodatkowa kontrola programowa w kontenerze: sprawdzone klipy = '+str(summary['software_qc_checked_clips'])+', klipy z flagami jakości do przeglądu = '+str(len(summary['software_quality_review']))+'. Szczegóły w report.json oraz renderer_settings.software_qc. Heurystyka niskiego ruchu może oznaczać normalne stanie/fazę zakupów, nie uszkodzenie dekodera; nie usuwamy jej flag automatycznie.', '',
        'Podzbiór porównawczy bez flag tej heurystyki: '+str(len(clean))+' MP4 w comparison-clean-manifest.jsonl. Zachowuje komplet czterech profili każdego zakwalifikowanego gracza. Nie oznacza zweryfikowanych etykiet oszustw ani niezależnie potwierdzonej synchronizacji.', '',
        'RAM: maksimum sumy RSS procesów zadania i jego klienta CS2, próbki co 5 s; współdzielone strony mogą być liczone ponownie. To nie pomiar private/commit ani całego systemu. GPU: pamięć całego urządzenia, także innych aplikacji. Dysk: katalog tej kolekcji i movie tego klienta; obejmuje wcześniejsze wyniki tej kolekcji, wyklucza grę, źródłowe DEM i obrazy Dockera. Podczas pilota działały zwykłe aplikacje i próby Dockera; to pomiar stanowiska roboczego, nie izolowany benchmark.', '',
        'Pełne POV zawierają żywe fragmenty po źródłowym zdarzeniu rozpoczęcia meczu plus 64 ticki; pomijają rozgrzewkę i martwego/rozłączonego gracza. Krótkie wcześniejsze próby mogą zawierać rozgrzewkę lub fazę zakupów. Filmy nie są ciągłym zapisem całego czasu DEM. Manifest zapisuje minimalny tick, mapę segmentów i szacowane ticki po cięciu. Dokładne wyrównanie eventów i obrazów wymaga dodatkowej weryfikacji.', '',
        'Źródło oznacza gracza w wybranym meczu jako isCheater=1. Utrata precyzji SteamID w źródłowym CSV uniemożliwia potwierdzony wybór POV cheatera; nie oznaczamy wszystkich graczy jako cheating. Krótki klip może nie zawierać obserwowalnego oszustwa. Wszystkie perspektywy i warianty danego meczu muszą pozostać w jednej grupie podziału danych.', '',
        'Błędy/niedokończone zadania: ' + str(len(rejected)) + '. Szczegóły w report.json. Postęp bieżącego renderu: state.json i live-metrics.json.', '']
    tmp = root / 'REPORT.md.tmp'
    tmp.write_text('\n'.join(lines), encoding='utf-8')
    tmp.replace(root / 'REPORT.md')
    return summary


def watch(root=DEFAULT):
    root = Path(root)
    previous = None
    while True:
        state = load_json(root / 'state.json')
        results = root / 'results.json'
        stamp = results.stat().st_mtime_ns if results.exists() else 0
        if stamp != previous:
            export(root)
            previous = stamp
        if state['status'] != 'rendering' or not psutil.pid_exists(state['pid']):
            return
        time.sleep(15)


def package(root=DEFAULT,include_full=False):
    """Portable internal pilot: completed MP4, original DEM, receipts and evidence."""
    root=Path(root).resolve()
    summary=export(root)
    rows=[json.loads(line) for line in (root/'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
    if not include_full:rows=[r for r in rows if r['renderer_settings']['probe_seconds']]
    if not rows:raise ValueError('No verified videos to package')
    members={}
    def add(path,member,digest=None):
        path=Path(path)
        if digest and sha256(path)!=digest:raise ValueError('Package input checksum mismatch: '+str(path))
        if member in members and members[member]!=path:raise ValueError('Conflicting package member')
        members[member]=path
        return member
    portable=copy.deepcopy(rows)
    for row in portable:
        row['video_path']=add(row['video_path'],f"videos/{row['renderer_settings']['variant']}/{row['clip_id']}.mp4",row['video_sha256'])
        row['raw_path']=add(row['raw_path'],'raw/'+row['raw_sha256']+'.dem',row['raw_sha256'])
        for sidecar in row['source_sidecars']:
            path=Path(sidecar['path'])
            member='receipts/'+hashlib.sha256(str(path.parent).encode()).hexdigest()[:16]+'/'+path.name
            sidecar['path']=add(path,member,sidecar['sha256'])
        for evidence in row['original_annotation'].get('match_presence_evidence',[]):
            evidence['csv_path']=add(evidence['csv_path'],'evidence/'+evidence['csv_sha256']+'.csv',evidence['csv_sha256'])
    target=root/'comparison-pilot.zip';partial=target.with_suffix('.zip.partial')
    projected=sum(p.stat().st_size for p in members.values())+5_000_000
    from .xguardian_bounded import directory_bytes
    clients={load_json(Path(r['video_path']).parent/'job.json')['client_root'] for r in rows}
    used=directory_bytes(root,volatile=True)+sum(directory_bytes(Path(c)/'game/csgo/csdm/movie',volatile=True) for c in clients)
    if used+projected>320_000_000_000 or shutil.disk_usage(root).free-projected<50*1024**3:
        raise ValueError('Package plus current collection would exceed the storage guard or free-space reserve')
    with zipfile.ZipFile(partial,'w',zipfile.ZIP_STORED,allowZip64=True) as archive:
        for member,path in sorted(members.items()):archive.write(path,member)
        archive.writestr('manifest.jsonl',''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in portable))
        clean=clean_comparisons(portable)
        archive.writestr('comparison-clean-manifest.jsonl',''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in clean))
        archive.writestr('package-summary.json',json.dumps(dict(videos=len(portable),include_full=include_full,
            clean_comparison_videos=len(clean),
            source_demos=len({r['raw_sha256'] for r in portable}),video_seconds=sum(r['duration_seconds'] for r in portable)),indent=2))
        if (root/'comparison-matrix.json').exists():
            matrix=load_json(root/'comparison-matrix.json')
            paths={r['clip_id']:r['video_path'] for r in portable}
            for player in matrix['players']:
                for clip in player['clips']:clip['video_path']=paths[clip['clip_id']]
            archive.writestr('comparison-matrix.json',json.dumps(matrix,indent=2))
        for name in ('report.json','REPORT.md','machine.json'):
            if (root/name).exists():archive.write(root/name,name)
        for path in root.glob('qa-*.jpg'):archive.write(path,'qa/'+path.name)
        archive.writestr('README.txt','PNW internal research pilot. Unzip and resolve manifest paths relative to this folder.\n'
            'All POV labels remain unlabeled. Match-level source evidence does not identify a verified cheating POV or interval.\n'
            'Keep every variant, POV and clip from the same match in one split group.\n'
            'Receipts retain original workstation paths for provenance. Scheduled source tick maps need independent alignment verification.\n'
            'REPORT.md/report.json describe the collection at packaging time; package-summary.json counts the actual bundle contents.\n'
            'comparison-clean-manifest.jsonl selects complete four-profile groups without software static-sequence flags; labels still need review.\n'
            'Review XGuardian/Valve usage terms before redistribution. No model training or public release is implied.\n')
    partial.replace(target)
    receipt=dict(path=str(target),bytes=target.stat().st_size,sha256=sha256(target),videos=len(rows),created_at=now())
    atomic_json(root/'package-receipt.json',receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['export', 'watch', 'package'])
    parser.add_argument('--root', default=str(DEFAULT))
    parser.add_argument('--include-full', action='store_true',help='Include full outputs in package only if the disk guard permits; default packages comparison samples')
    args = parser.parse_args()
    if args.action == 'watch':
        watch(args.root)
    elif args.action == 'package':
        print(json.dumps(package(args.root,args.include_full),indent=2))
    else:
        result = export(args.root)
        print(json.dumps({k: v for k, v in result.items() if k not in ('costs',)}, indent=2))


if __name__ == '__main__':
    main()
