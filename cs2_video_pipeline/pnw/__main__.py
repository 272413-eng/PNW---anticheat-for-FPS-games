import argparse
import json
import logging
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from .acquire import download, plan, atomic_json, sha256
from .core import read_jsonl, write_jsonl


def parse_demo(path, output):
    from demoparser2 import DemoParser
    import importlib.metadata
    parser = DemoParser(str(path))
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    header = parser.parse_header()
    events = parser.parse_events(['player_death', 'round_start', 'round_end'])
    counts = {}
    files = []
    for name, df in events:
        dest = out / (name + '.parquet')
        df.to_parquet(dest, index=False)
        counts[name] = len(df)
        files.append(dict(path=dest.as_posix(), sha256=sha256(dest)))
    atomic_json(out/'parse-report.json', dict(raw_sha256=sha256(path), raw_path=str(path), header=header,
                event_counts=counts, files=files, parser_version=importlib.metadata.version('demoparser2'),
                label='unlabeled', rendered=False))


def main():
    p = argparse.ArgumentParser(description='PNW bounded acquisition and MP4 pilot')
    p.add_argument('stage', choices=['plan','download','normalize','validate','report','parse','extract','render','discover'])
    p.add_argument('--config', default='configs/pilot.json')
    p.add_argument('--assets', default='configs/assets.json')
    p.add_argument('--max-bytes', type=int, default=150_000_000)
    p.add_argument('--max-files', type=int, default=16)
    p.add_argument('--input')
    p.add_argument('--output', default='data/interim/demo')
    a = p.parse_args()
    Path('data/reports').mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[logging.FileHandler('data/reports/pipeline.log', encoding='utf-8'), logging.StreamHandler()])
    if a.stage in ('plan','download'):
        assets = json.loads(Path(a.assets).read_text(encoding='utf-8'))
        result = plan(assets, a.max_bytes, a.max_files)
        atomic_json('data/reports/download-plan.json', result)
        if result['estimated_peak_bytes'] > result['free_bytes']:
            raise ValueError('Insufficient disk space for conservative pilot estimate')
        if a.stage == 'download':
            for asset in assets:
                download(asset, a.max_bytes)
            write_jsonl('data/raw/manifest.jsonl', [dict(asset,
                observed_sha256=sha256(asset['path']),
                receipt_path=asset['path']+'.receipt.json') for asset in assets])
        print(json.dumps({k:v for k,v in result.items() if k != 'assets'}))
    elif a.stage == 'normalize':
        from .video import normalize
        print('clips:', len(normalize(json.loads(Path(a.config).read_text(encoding='utf-8')))))
    elif a.stage == 'validate':
        from .video import validate_video
        from jsonschema import validate
        schema = json.loads(Path('configs/manifest.schema.json').read_text(encoding='utf-8'))
        rows = read_jsonl('data/processed/manifest.jsonl')
        if not rows:
            raise ValueError('Empty pilot manifest')
        results = []
        for row in rows:
            validate(row, schema)
            if sha256(row['video_path']) != row['video_sha256'] or sha256(row['raw_path']) != row['raw_sha256']:
                raise ValueError('Manifest checksum mismatch')
            for ev in row['events']:
                if sha256(ev['path']) != ev['sha256'] or sha256(ev['raw_path']) != ev['raw_sha256']:
                    raise ValueError('Event checksum mismatch')
                for e in read_jsonl(ev['path']):
                    if not 0 <= e['clip_seconds'] < row['duration_seconds']:
                        raise ValueError('Event outside clip')
            for sidecar in row['source_sidecars']:
                if sha256(sidecar['path']) != sidecar['sha256']:
                    raise ValueError('Source sidecar checksum mismatch')
            if row.get('source_timing'):
                timing=row['source_timing']
                if sha256(timing['pts_path']) != timing['pts_sha256']:
                    raise ValueError('Native timestamp checksum mismatch')
                if timing['first_kept_pts'] < row['start_seconds'] or timing['last_kept_pts'] >= row['end_seconds']:
                    raise ValueError('Native PTS outside requested interval')
            from .core import ticks, normalize_label
            if tuple((row['start_tick'],row['end_tick'])) != ticks(row['start_seconds'],row['end_seconds'],
                    None if row['start_tick'] is None else row['start_tick']-row['start_seconds']*row['tick_rate'],row['tick_rate']):
                raise ValueError('Tick/time mismatch')
            if (row['start_tick'] is not None or row['events']) and row['alignment_status'] != 'verified':
                raise ValueError('Unverified tick alignment in manifest')
            original = normalize_label(row['original_annotation'])
            if any(row[k] != original[k] for k in ('label','cheat_types','label_scope','evidence_type','evidence_ref','verification_status')):
                raise ValueError('Label mapping does not match preserved annotation')
            qc = validate_video(row['video_path'], dict(width=row['width'],height=row['height'],fps=row['output_fps']),row['duration_seconds'])
            results.append(dict(clip_id=row['clip_id'],**qc))
        if len({r['clip_id'] for r in rows}) != len(rows):
            raise ValueError('Duplicate clip ids')
        atomic_json('data/reports/validation.json', results)
        if not all(r['ok'] for r in results):
            raise ValueError('Video validation failed')
        print('validated:',len(results))
    elif a.stage == 'report':
        from collections import Counter
        rows = read_jsonl('data/processed/manifest.jsonl')
        result = {}
        for source in sorted({r['source'] for r in rows}):
            rr = [r for r in rows if r['source']==source]
            result[source] = dict(clips=len(rr), hours=sum(r['duration_seconds'] for r in rr)/3600,
                labels=dict(Counter(r['label'] for r in rr)),groups=len({r['group_id'] for r in rr}))
        if Path('data/raw/manifest.jsonl').exists():
            raw = read_jsonl('data/raw/manifest.jsonl')
            for source in sorted({r['source'] for r in raw}):
                rr = [r for r in raw if r['source']==source]
                result.setdefault(source,dict(clips=0,hours=0,labels={},groups=0))
                result[source].update(downloaded_files=len(rr),raw_bytes=sum(r['size'] for r in rr))
        atomic_json('data/reports/counts.json',result)
        print(json.dumps(result))
    elif a.stage == 'parse':
        parse_demo(a.input, a.output)
    elif a.stage == 'extract':
        # Single ZIP only. Split .tar.zst requires explicit assembly outside this bounded pilot.
        with zipfile.ZipFile(a.input) as z:
            if len(z.infolist()) > a.max_files or sum(x.file_size for x in z.infolist()) > a.max_bytes:
                raise ValueError('Extraction budget exceeded')
            root = Path(a.output).resolve()
            for x in z.infolist():
                target = (root/x.filename).resolve()
                if not target.is_relative_to(root) or (x.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('Unsafe archive member')
            z.extractall(root)
    elif a.stage == 'render':
        c = json.loads(Path(a.config).read_text(encoding='utf-8'))
        if not shutil.which('csdm') or not Path(c.get('cs2_exe','')).is_file():
            raise RuntimeError('Rendering blocked: configure a compatible CS2 install and CS Demo Manager (csdm). Parsing does not render pixels.')
        # Explicit local renderer command with audited settings is required; never execute downloaded code implicitly.
        settings = c.get('renderer_settings',{})
        if settings.get('xray') is not False or settings.get('perspective') != 'player_pov':
            raise ValueError('Renderer must declare xray=false and player_pov')
        subprocess.run(c['command'], check=True, shell=False)
    elif a.stage == 'discover':
        sources = json.loads(Path('configs/discovery.json').read_text(encoding='utf-8'))
        for key, url in sources.items():
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read(8_000_001)
                if len(data)>8_000_000:
                    raise ValueError('Discovery response exceeds 8 MB')
                atomic_json(Path('data/discovery')/(key+'.json'),json.loads(data))


if __name__ == '__main__':
    main()
