"""Repeat real pilot processing and metadata import, assert stable content/cache."""
import json
from pathlib import Path
import subprocess
import sys
from pnw.acquire import sha256,atomic_json
from pnw.core import read_jsonl
from pnw.remotezip import RangeReader,selected_extract
from pnw.xguardian_labels import import_labels

manifest=Path('data/processed/manifest.jsonl')
annotations=Path('data/processed/annotations/xguardian.jsonl')
rows=read_jsonl(manifest)
paths=[manifest,annotations]+[Path(r['video_path']) for r in rows]
before={p.as_posix():dict(sha256=sha256(p),mtime_ns=p.stat().st_mtime_ns) for p in paths}
subprocess.run([sys.executable,'-m','pnw','normalize'],check=True)
label_source=next(Path('data/raw/xguardian-selected').rglob('test.csv'))
import_labels(label_source)
for p in paths:
    assert sha256(p)==before[p.as_posix()]['sha256'],p
for p in paths[2:]:
    assert p.stat().st_mtime_ns==before[p.as_posix()]['mtime_ns'],p
asset=json.loads(Path('data/discovery/xguardian_artifacts.json').read_text())['files'][0]
r=RangeReader(asset['links']['self'],asset['size'],budget=0)
selected_extract(r,json.loads(Path('configs/xguardian-label-members.json').read_text()),'data/raw/xguardian-selected')
assert r.transferred==0
atomic_json('data/reports/idempotence.json',dict(manifest_hash_unchanged=True,annotations_hash_unchanged=True,
    video_hashes_unchanged=True,video_mtimes_unchanged=True,remotezip_cache_transferred_bytes=0,files=before))
