"""Auditable cleanup of native frames, restricted to known jobs with preserved DEMs.

Default is a dry plan. Unknown captures, original DEMs, game files and MP4s are
never candidates. Discarding unfinished captures is an explicit separate option.
"""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET
import psutil
from .acquire import atomic_json,sha256
from .render_jobs import ROOT,exclusive_lock

EXTENSIONS={'.tga','.wav','.jpg'}
PREFIX=re.compile(r'^pnw10_\d{7}_p\d{2}_c\d{4}$')


def now():return datetime.now(timezone.utc).isoformat()


def raw_directory(client):
    client=Path(client).resolve();raw=client/'game/csgo/csdm/movie'
    if raw.resolve()!=raw:raise ValueError('Native movie directory may not be a link/junction')
    return client,raw


def ensure_idle(client,raw):
    exe=(client/'game/bin/win64/cs2.exe').resolve()
    for process in psutil.process_iter(['pid','name','exe','cmdline']):
        try:
            info=process.info;args=' '.join(info['cmdline'] or []).replace('\\','/').lower()
            if info['exe'] and Path(info['exe']).resolve()==exe:raise RuntimeError(f'CS2 client is running (PID {info["pid"]}); cleanup refused')
            if 'ffmpeg' in info['name'].lower() and str(raw).replace('\\','/').lower() in args:
                raise RuntimeError(f'Native encoder is running (PID {info["pid"]}); cleanup refused')
        except (psutil.NoSuchProcess,psutil.AccessDenied):continue


def manifests(roots):
    seen=set()
    for root in roots:
        root=Path(root).resolve()
        candidates=([root/'manifest.json'] if (root/'manifest.json').exists() else [])+list(root.glob('*/manifest.json'))
        for path in candidates:
            if path.resolve() not in seen:seen.add(path.resolve());yield path.resolve()


def capture_registry(roots):
    registry={};conflicts=set()
    for manifest in manifests(roots):
        try:state=json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        if not isinstance(state.get('players'),list) or not re.fullmatch('[0-9a-f]{64}',state.get('source_demo_sha256','')):continue
        sources=[state.get('source_demo'),state.get('demo')]
        job=manifest.parent/'job.json'
        if job.exists():
            data=json.loads(job.read_text(encoding='utf-8'));sources=[data.get('source_demo'),data.get('demo')]+sources
        sources=list(dict.fromkeys(str(Path(s).resolve()) for s in sources if s))
        prefixes={}
        for player in state['players']:
            for chunk in player.get('chunks',[])+player.get('excluded_loading_chunks',[]):
                if chunk.get('prefix'):prefixes[chunk['prefix']]=dict(chunk=chunk,player=player)
        # Pending captures acquire their prefix only after encoding. The XML
        # schedule is the durable record linking failed attempts to this DEM.
        for xml in (manifest.parent/'_work').glob('*.xml'):
            try:
                for entry in ET.parse(xml).iter('c'):
                    for prefix in re.findall(r'\bstartmovie\s+([A-Za-z0-9_]+)',entry.text or ''):prefixes.setdefault(prefix,{})
            except (OSError,ET.ParseError):continue
        for prefix,info in prefixes.items():
            if not PREFIX.fullmatch(prefix):continue
            entry=dict(prefix=prefix,manifest=str(manifest),source_sha256=state['source_demo_sha256'],sources=sources,**info)
            if prefix in registry and registry[prefix]['manifest']!=str(manifest):conflicts.add(prefix)
            else:registry[prefix]=entry
    for prefix in conflicts:registry.pop(prefix,None)
    return registry


def valid_source(entry,cache):
    digest=entry['source_sha256']
    if digest in cache:return cache[digest]
    key=(digest,tuple(entry['sources']))
    if key in cache:return cache[key]
    for value in entry['sources']:
        path=Path(value)
        if path.is_file() and path.suffix.lower()=='.dem' and sha256(path)==digest:
            cache[digest]=str(path);return str(path)
    cache[key]=None;return None


def verified_encoded(entry,cache):
    candidates=[];chunk=entry.get('chunk',{});player=entry.get('player',{})
    if chunk.get('status')=='encoded':candidates.append((chunk.get('video'),chunk.get('validation',{})))
    if player.get('status')=='complete':candidates.append((player.get('output'),player.get('validation',{})))
    for value,qc in candidates:
        if not value or not qc.get('full_decode_ok'):continue
        path=Path(value)
        if not path.is_file() or path.stat().st_size!=qc.get('bytes'):continue
        digest=qc.get('sha256')
        if digest:
            key=(str(path.resolve()),path.stat().st_mtime_ns)
            if key not in cache:cache[key]=sha256(path)
            if cache[key]!=digest:continue
        return True
    return False


def plan_cleanup(client,job_roots,discard_unencoded=False,min_age_seconds=3600):
    client,raw=raw_directory(client);ensure_idle(client,raw)
    registry=capture_registry(job_roots);source_cache={};encoded_cache={};files=[];counts=Counter();sizes=Counter();used={}
    for parent,dirs,names in os.walk(raw,followlinks=False):
        for name in dirs+names:
            p=Path(parent)/name
            if getattr(p.lstat(),'st_file_attributes',0)&0x400 or p.is_symlink():raise ValueError(f'Link/junction inside raw workspace: {p}')
        for name in names:
            path=Path(parent)/name;stat=path.stat();prefix=None
            category='unknown_or_protected'
            if path.suffix.lower() in EXTENSIONS and re.fullmatch(r'\d{4}(?:_\d{2}){5}',path.parent.name):
                if path.suffix.lower()=='.wav':prefix=path.stem
                else:
                    match=re.fullmatch(r'(pnw10_\d{7}_p\d{2}_c\d{4})\d+\.(?:tga|jpg)',name,re.I)
                    if match:prefix=match[1]
                entry=registry.get(prefix)
                if entry:
                    source=valid_source(entry,source_cache)
                    if not source:category='source_missing_or_changed'
                    elif time.time()-stat.st_mtime<min_age_seconds:category='too_recent'
                    elif verified_encoded(entry,encoded_cache):category='encoded_redundant'
                    else:category='unencoded_regenerable'
            action=category=='encoded_redundant' or (category=='unencoded_regenerable' and discard_unencoded)
            counts[category]+=1;sizes[category]+=stat.st_size
            if action:
                files.append(dict(relative=path.relative_to(raw).as_posix(),bytes=stat.st_size,mtime_ns=stat.st_mtime_ns,prefix=prefix,category=category))
                entry=registry[prefix]
                used[prefix]=dict(manifest=entry['manifest'],source_path=source_cache[entry['source_sha256']],source_sha256=entry['source_sha256'])
    return dict(schema_version=1,created_at=now(),client_root=str(client),raw_root=str(raw),
        job_roots=[str(Path(p).resolve()) for p in job_roots],discard_unencoded=discard_unencoded,min_age_seconds=min_age_seconds,
        categories={key:dict(files=counts[key],bytes=sizes[key]) for key in counts},
        total_bytes=sum(sizes.values()),delete_bytes=sum(f['bytes'] for f in files),delete_files=len(files),captures=used,files=files,
        consequence='Unencoded captures must be collected again from their unchanged original DEM. Existing MP4 and DEM files are not deleted.')


def apply_plan(plan,report_path):
    client,raw=raw_directory(plan['client_root'])
    if str(raw)!=plan['raw_root']:raise ValueError('Plan raw root differs from the allowed client movie path')
    report_path=Path(report_path).resolve()
    if report_path.is_relative_to(raw):raise ValueError('Cleanup receipts must be outside the raw capture directory')
    result=dict(started_at=now(),raw_root=str(raw),deleted_files=0,deleted_bytes=0,skipped_changed=0,discard_unencoded=plan['discard_unencoded'],deleted_relative_paths=[])
    # Validate every resolved target and original DEM BEFORE deleting the first file.
    cache={}
    for entry in plan['captures'].values():
        source=Path(entry['source_path'])
        if entry['source_sha256'] not in cache:
            if not source.is_file() or sha256(source)!=entry['source_sha256']:raise ValueError('Original DEM changed since cleanup plan')
            cache[entry['source_sha256']]=True
    for file in plan['files']:
        path=(raw/file['relative']).resolve()
        if not path.is_relative_to(raw) or path.suffix.lower() not in EXTENSIONS:raise ValueError('Cleanup target escapes native workspace')
        if not re.fullmatch(r'\d{4}(?:_\d{2}){5}',path.parent.name):raise ValueError('Not a native timestamp directory')
        prefix=file['prefix']
        if prefix not in plan['captures'] or not PREFIX.fullmatch(prefix):raise ValueError('Unknown capture in cleanup plan')
        if not re.fullmatch(re.escape(prefix)+r'(?:\d+\.(?:tga|jpg)|\.wav)',path.name,re.I):raise ValueError('Unexpected native capture filename')
        if file['category']!='encoded_redundant' and not (file['category']=='unencoded_regenerable' and plan['discard_unencoded']):raise ValueError('Unapproved cleanup category')
    with exclusive_lock(client/'.pnw-render.lock'):
        ensure_idle(client,raw);atomic_json(report_path,dict(result,status='deleting',plan=plan))
        touched=set();complete=False
        try:
            for file in plan['files']:
                path=(raw/file['relative']).resolve()
                # Recheck confinement and metadata against junction swaps/changed files.
                if not path.is_relative_to(raw):raise ValueError('Raw target changed location')
                if not path.exists():continue
                stat=path.stat()
                if stat.st_size!=file['bytes'] or stat.st_mtime_ns!=file['mtime_ns']:
                    result['skipped_changed']+=1;continue
                path.unlink();touched.add(path.parent);result['deleted_files']+=1;result['deleted_bytes']+=stat.st_size;result['deleted_relative_paths'].append(file['relative'])
            for folder in touched:
                # rmdir removes empty directories only; never recursive deletion.
                if folder.resolve().is_relative_to(raw):
                    try:folder.rmdir()
                    except OSError:pass
            complete=True
        finally:atomic_json(report_path,dict(result,status='finished' if complete else 'interrupted_or_failed',finished_at=now(),plan=plan))
    return result


def default_roots():
    return [ROOT/'XGuardian-Pilot/videos',ROOT/'data/full-demo-10pov',ROOT/'data/rendered',ROOT/'data/team-proof/videos']


def summarize(plan):return {k:v for k,v in plan.items() if k not in ('files','captures')}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['plan','apply']);ap.add_argument('--client-root',required=True)
    ap.add_argument('--job-root',action='append');ap.add_argument('--discard-unencoded',action='store_true')
    ap.add_argument('--plan-file',default=str(ROOT/'data/reports/native-cleanup-plan.json'))
    args=ap.parse_args();plan=plan_cleanup(args.client_root,args.job_root or default_roots(),args.discard_unencoded)
    atomic_json(args.plan_file,plan)
    if args.action=='apply':
        stamp=datetime.now().strftime('%Y%m%d-%H%M%S');result=apply_plan(plan,ROOT/f'data/reports/native-cleanup-{stamp}.json')
        print(json.dumps({k:v for k,v in result.items() if k!='deleted_relative_paths'},indent=2))
    else:print(json.dumps(summarize(plan),indent=2))


if __name__=='__main__':main()
