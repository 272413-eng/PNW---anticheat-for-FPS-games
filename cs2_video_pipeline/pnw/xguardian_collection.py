"""Download all pinned XGuardian artifacts/raw parts and inventory complete DEMs by patch.

Explicit full-collection command: large downloads are never part of the small pilot defaults.
"""
import argparse
import bisect
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import csv
from contextlib import nullcontext
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
import zstandard
from .acquire import atomic_json,sha256
from .demo_header import read_header,version_folder
from .demo_framing import inspect_demo


def now():return datetime.now(timezone.utc).isoformat()


def safe_target(root,name):
    if '\\' in name or ':' in name or name.startswith('/') or '..' in Path(name).parts:
        raise ValueError('Unsafe archive path')
    target=(Path(root)/name).resolve()
    if not target.is_relative_to(Path(root).resolve()):raise ValueError('Archive path escapes collection root')
    return target


def check_space(path,needed,reserve):
    path=Path(path);path.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(path).free<needed+reserve:raise OSError(f'Insufficient free space: {path}')


def downloaded_path(asset):return Path(asset['path'])


def download_asset(asset,stop,reserve,chunk_bytes=128*1024*1024):
    """Append/resume original asset; completion exists only with verified publisher MD5 receipt."""
    dest=downloaded_path(asset);dest.parent.mkdir(parents=True,exist_ok=True)
    state=dest.with_suffix(dest.suffix+'.download.json');receipt=dest.with_suffix(dest.suffix+'.verified.json')
    if receipt.exists() and dest.exists():
        previous=json.loads(receipt.read_text(encoding='utf-8'))
        if previous['publisher_md5']==asset['checksum'].split(':',1)[1] and dest.stat().st_size==asset['size'] and previous.get('mtime_ns')==dest.stat().st_mtime_ns:
            return previous
    attempts=0;last_update=0
    while True:
        if stop.is_set():raise InterruptedError('Collection stopped; partial files retained')
        offset=dest.stat().st_size if dest.exists() else 0
        if offset>asset['size']:raise ValueError('Existing asset exceeds declared size')
        if offset==asset['size']:break
        end=min(asset['size'],offset+chunk_bytes)-1
        check_space(dest.parent,end-offset+1,reserve)
        try:
            req=urllib.request.Request(asset['url'],headers={'Range':f'bytes={offset}-{end}','Accept-Encoding':'identity'})
            with urllib.request.urlopen(req,timeout=90) as r:
                if r.status!=206 or r.headers.get('Content-Range')!=f'bytes {offset}-{end}/{asset["size"]}':
                    raise ValueError('Server must honor exact requested byte range')
                with dest.open('ab') as out:
                    while offset<=end:
                        if stop.is_set():raise InterruptedError('Collection stopped')
                        b=r.read(min(1024*1024,end-offset+1))
                        if not b:raise OSError('Truncated HTTP range')
                        out.write(b);offset+=len(b)
                        if time.monotonic()-last_update>=2:
                            out.flush();atomic_json(state,dict(status='downloading',bytes=offset,total_bytes=asset['size'],updated_at=now()))
                            last_update=time.monotonic()
            attempts=0
        except InterruptedError:raise
        except Exception as e:
            attempts+=1
            logging.warning('Retry %d for %s: %s',attempts,dest.name,type(e).__name__)
            atomic_json(state,dict(status='retrying',bytes=dest.stat().st_size if dest.exists() else 0,total_bytes=asset['size'],error=str(e),updated_at=now()))
            if attempts>=24:raise
            delay=min(300,2**min(attempts,8))
            if isinstance(e,urllib.error.HTTPError) and e.code==429:
                try:delay=max(delay,int(e.headers.get('Retry-After','60')))
                except ValueError:delay=max(delay,60)
            if stop.wait(delay):raise InterruptedError('Collection stopped')
    atomic_json(state,dict(status='verifying_md5_sha256',bytes=asset['size'],total_bytes=asset['size'],updated_at=now()))
    md5=hashlib.md5();sha=hashlib.sha256()
    with dest.open('rb') as src:
        while b:=src.read(8*1024*1024):
            if stop.is_set():raise InterruptedError('Stopped while verifying')
            md5.update(b);sha.update(b)
    expected=asset['checksum'].split(':',1)[1]
    if md5.hexdigest()!=expected:
        atomic_json(state,dict(status='checksum_failed',error='Publisher MD5 mismatch; file retained, not trusted',updated_at=now()))
        raise ValueError(f'Publisher MD5 mismatch: {dest}')
    result=dict(asset=asset,publisher_md5=expected,sha256=sha.hexdigest(),bytes=asset['size'],mtime_ns=dest.stat().st_mtime_ns,verified_at=now())
    atomic_json(receipt,result);atomic_json(state,dict(status='verified',bytes=asset['size'],total_bytes=asset['size'],updated_at=now()))
    logging.info('Publisher checksum verified: %s',dest)
    return result


class GrowingParts(io.RawIOBase):
    """Read concatenated parts while bounded download workers append to them."""
    def __init__(self,parts,stop,stop_file):
        self.parts=parts;self.stop=stop;self.stop_file=Path(stop_file);self.position=0
        self.ends=[];total=0
        for part in parts:total+=part['size'];self.ends.append(total)
    def readable(self):return True
    def read(self,n=-1):
        if n<0:raise ValueError('Unbounded compressed read prohibited')
        result=[]
        while n and self.position<self.ends[-1]:
            if self.stop.is_set() or self.stop_file.exists():raise InterruptedError('Collection stopped')
            index=bisect.bisect_right(self.ends,self.position)
            base=0 if index==0 else self.ends[index-1];offset=self.position-base
            part=self.parts[index];path=Path(part['path'])
            available=max(0,min(part['size'],path.stat().st_size)-offset) if path.exists() else 0
            if not available:
                self.stop.wait(.5);continue
            count=min(n,available)
            with path.open('rb') as src:src.seek(offset);data=src.read(count)
            if not data:self.stop.wait(.1);continue
            result.append(data);n-=len(data);self.position+=len(data)
        return b''.join(result)
    def readinto(self,buffer):
        data=self.read(len(buffer));buffer[:len(data)]=data;return len(data)


def database(root):
    db=sqlite3.connect(Path(root)/'inventory.sqlite')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS demos (source_key TEXT PRIMARY KEY, sha256 TEXT, patch TEXT, size INTEGER, path TEXT, record TEXT)')
    db.execute('CREATE INDEX IF NOT EXISTS demo_sha ON demos(sha256)')
    db.execute('CREATE TABLE IF NOT EXISTS members (name TEXT PRIMARY KEY, size INTEGER, status TEXT, detail TEXT)')
    db.commit();return db


def export_inventory(root,db,complete=False,force_manifest=False,budget=None):
    root=Path(root)
    if budget is not None:
        # Allow for a second manifest during atomic replacement, JSON reports and SQLite metadata.
        estimate=db.execute('SELECT coalesce(sum(length(CAST(record AS BLOB))+1),0) FROM demos').fetchone()[0]
        estimate+=db.execute('SELECT coalesce(sum(length(CAST(detail AS BLOB))),0) FROM members').fetchone()[0]
        budget.check(estimate*2+1024*1024,control=True)
    versions=[]
    for patch,count,unique,total in db.execute('SELECT patch,count(*),count(DISTINCT sha256),sum(size) FROM demos GROUP BY patch ORDER BY patch'):
        versions.append(dict(patch_version=patch,source_dem_records=count,unique_dem_files=unique,logical_demo_bytes=total,
            playback_compatibility_verified=False))
    with (root/'versions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['patch_version','source_dem_records','unique_dem_files','logical_demo_bytes','playback_compatibility_verified']);writer.writeheader();writer.writerows(versions)
    unknown=db.execute("SELECT count(*) FROM members WHERE status IN ('unexamined_container','container_error')").fetchone()[0]
    errors=[dict(tar_member=name,size=size,status=status,detail=json.loads(detail)) for name,size,status,detail in
            db.execute("SELECT name,size,status,detail FROM members WHERE status='container_error'")]
    atomic_json(root/'container-errors.json',dict(updated_at=now(),errors=errors,
        note='Source corruption is not confirmed until all publisher checksums pass. Originals retained.'))
    atomic_json(root/'versions.json',dict(updated_at=now(),scan_complete=complete,unexamined_containers=unknown,
        demo_records=db.execute('SELECT count(*) FROM demos').fetchone()[0],
        unique_demo_files=db.execute('SELECT count(DISTINCT sha256) FROM demos').fetchone()[0],versions=versions,
        note='Numeric patch from original DEM header. This is a version census, not a playback compatibility certification.'))
    if complete or force_manifest or not (root/'manifest.jsonl').exists() or db.execute('SELECT count(*) FROM demos').fetchone()[0]%250==0:
        tmp=root/'manifest.jsonl.tmp'
        with tmp.open('w',encoding='utf-8') as f:
            for (record,) in db.execute('SELECT record FROM demos ORDER BY source_key'):f.write(record+'\n')
        tmp.replace(root/'manifest.jsonl')


def store_demo(root,db,source_key,src,size,provenance,reserve,budget=None,selection=None):
    if db.execute('SELECT 1 FROM demos WHERE source_key=?',(source_key,)).fetchone():return
    if selection is not None and not selection.should_store(db,size,provenance):return
    with budget.reserve(size) if budget is not None else nullcontext():
        _store_demo(root,db,source_key,src,size,provenance,reserve)
    if selection is not None:selection.after_store(db,source_key)


def _store_demo(root,db,source_key,src,size,provenance,reserve):
    if db.execute('SELECT 1 FROM demos WHERE source_key=?',(source_key,)).fetchone():return
    root=Path(root);check_space(root/'work',size,reserve)
    class HeaderRecorder:
        def __init__(self,source):self.source=source;self.data=bytearray()
        def read(self,n):
            data=self.source.read(n);self.data.extend(data);return data
    recorder=HeaderRecorder(src)
    try:header,prefix=read_header(recorder)
    except Exception as e:
        prefix=bytes(recorder.data);header=dict(game='unknown',patch_version=None,header_status='unreadable_or_unsupported',header_error=str(e))
    tmp=root/'work'/(hashlib.sha256(source_key.encode()).hexdigest()+'.dem.part')
    h=hashlib.sha256();count=0
    with tmp.open('wb') as out:
        if prefix:out.write(prefix);h.update(prefix);count+=len(prefix)
        while b:=src.read(1024*1024):
            count+=len(b)
            if count>size:raise ValueError('DEM exceeds declared member size')
            out.write(b);h.update(b)
    if count!=size:raise ValueError('Truncated original DEM member')
    digest=h.hexdigest();existing=db.execute('SELECT path FROM demos WHERE sha256=? LIMIT 1',(digest,)).fetchone()
    original_name=Path(provenance['demo_member']).name
    safe_stem=''.join(c if c.isalnum() or c in '-_.' else '_' for c in Path(original_name).stem)[:160]
    folder=version_folder(header)
    dest=root/'demos'/folder/(safe_stem+'__'+digest[:12]+'.dem')
    dest.parent.mkdir(parents=True,exist_ok=True)
    if existing:
        # Exact duplicate content needs no second physical copy. Retain every source record in SQLite.
        dest=Path(existing[0]);tmp.unlink()
    elif dest.exists():
        if sha256(dest)!=digest:raise ValueError('Unexpected filename collision')
        tmp.unlink()
    else:tmp.replace(dest)
    try:framing=inspect_demo(dest) if header['game']=='CS2' else None;framing_error=None
    except Exception as e:framing=None;framing_error=str(e)
    record=dict(source='xguardian_raw',source_key=source_key,demo_path=dest.as_posix(),demo_bytes=size,
        demo_sha256=digest,header=header,patch_version=header.get('patch_version'),
        folder=folder,original_filename=original_name,provenance=provenance,framing=framing,framing_error=framing_error,
        label='unlabeled',playback_compatibility_verified=False,extracted_at=now())
    patch=header.get('patch_version') or ('not_CS2' if header['game']=='CSGO' else 'unknown')
    db.execute('INSERT INTO demos VALUES(?,?,?,?,?,?)',(source_key,digest,patch,size,dest.as_posix(),json.dumps(record,ensure_ascii=False)));db.commit()


def scan_raw(config,stop):
    root=Path(config['root']);db=database(root)
    budget=config.get('_budget')
    parts=config['parts'];raw=config.get('_raw_reader') or GrowingParts(parts,stop,root/'STOP.request')
    buffered=io.BufferedReader(raw,buffer_size=1024*1024)
    try:
        frame=zstandard.get_frame_parameters(buffered.peek(32)[:32])
        if frame.window_size>config['max_zstd_window_bytes']:raise ValueError('Zstandard memory window exceeds declared budget')
        dec=zstandard.ZstdDecompressor(max_window_size=config['max_zstd_window_bytes']).stream_reader(buffered,read_across_frames=True)
    except BaseException:
        buffered.close();db.close();raise
    complete=False;member_count=0
    try:
        with tarfile.open(fileobj=dec,mode='r|') as tar:
            for member in tar:
                if stop.is_set() or (root/'STOP.request').exists():raise InterruptedError('Collection stopped')
                member_count+=1
                if db.execute("SELECT 1 FROM members WHERE name=? AND status!='failed'",(member.name,)).fetchone():continue
                lower=member.name.lower()
                if not member.isfile():
                    db.execute('INSERT OR REPLACE INTO members VALUES(?,?,?,?)',(member.name,member.size,'directory_or_link','not followed'));db.commit();continue
                if lower.endswith('.dem'):
                    provenance=dict(tar_member=member.name,demo_member=member.name,container='tar',source_parts=[p['record_id'] for p in parts])
                    if budget is None:
                        with tar.extractfile(member) as src:
                            store_demo(root,db,member.name+'|direct',src,member.size,provenance,config['reserve_bytes'])
                    else:
                        if member.size>config['max_demo_bytes']:raise ValueError('Direct DEM exceeds configured size limit')
                        spool=root/'work'/('direct-'+hashlib.sha256(member.name.encode()).hexdigest()+'.dem.part')
                        with budget.reserve(member.size) as reservation:
                            with tar.extractfile(member) as src,spool.open('wb') as out:
                                while b:=src.read(1024*1024):out.write(b);reservation.consume(len(b))
                        if spool.stat().st_size!=member.size:raise ValueError('Truncated direct DEM in TAR')
                        with spool.open('rb') as src:
                            store_demo(root,db,member.name+'|direct',src,member.size,provenance,config['reserve_bytes'],budget,config.get('_selection'))
                        spool.unlink()
                    status='dem_extracted';detail='entire original member'
                elif lower.endswith('.zip'):
                    if member.size>config['max_nested_zip_bytes']:raise ValueError('Nested ZIP exceeds safe temporary budget')
                    check_space(root/'work',member.size,config['reserve_bytes'])
                    spool=root/'work'/('container-'+hashlib.sha256(member.name.encode()).hexdigest()+'.zip')
                    with budget.reserve(member.size) if budget is not None else nullcontext() as reservation:
                        with tar.extractfile(member) as src,spool.open('wb') as out:
                            while b:=src.read(1024*1024):
                                out.write(b)
                                if reservation is not None:reservation.consume(len(b))
                    if spool.stat().st_size!=member.size:raise ValueError('Truncated TAR member while spooling ZIP')
                    try:
                        inspect_nested_zip(config,root,db,member,spool,parts)
                    except zipfile.BadZipFile as e:
                        # A damaged inner archive must not prevent downloading the remaining originals.
                        quarantine=root/'quarantine';quarantine.mkdir(exist_ok=True)
                        target=quarantine/spool.name;spool.replace(target)
                        status='container_error'
                        detail=json.dumps(dict(error=str(e),preserved_path=target.as_posix(),sha256=sha256(target),
                            original_tar_member_bytes=member.size,source_checksum_status='pending_full_source_verification'))
                        logging.warning('Inner ZIP quarantined: %s (%s)',member.name,e)
                    else:
                        row=db.execute('SELECT status,detail FROM members WHERE name=?',(member.name,)).fetchone()
                        status,detail=row
                        spool.unlink()  # Only temporary spool; original source parts are retained.
                else:
                    status='unexamined_container' if lower.endswith(('.7z','.rar','.tar','.zst','.gz')) else 'retained_in_source_archive'
                    detail='Original is preserved in complete downloaded source parts'
                db.execute('INSERT OR REPLACE INTO members VALUES(?,?,?,?)',(member.name,member.size,status,detail));db.commit()
                export_inventory(root,db,budget=budget)
                atomic_json(root/'scan-status.json',dict(status='scanning',tar_members=member_count,compressed_position=raw.position,updated_at=now()))
        # Drain the decompressor to check the outer frame checksum and detect missing trailing parts.
        while dec.read(1024*1024):pass
        if raw.position!=raw.ends[-1]:raise ValueError('Compressed source not fully consumed; census is not complete')
        complete=True
        atomic_json(root/'scan-status.json',dict(status='complete',tar_members=member_count,compressed_position=raw.position,
            zstd_end_of_frame_checked=True,updated_at=now()))
    finally:
        dec.close();buffered.close()
        try:export_inventory(root,db,complete,force_manifest=True,budget=budget)
        finally:db.close()


def inspect_nested_zip(config,root,db,member,spool,parts):
    with zipfile.ZipFile(spool) as z:
        if len(z.infolist())>config['max_zip_entries']:raise ValueError('ZIP entry count limit exceeded')
        unseen=[];n=0
        for info in z.infolist():
            safe_target(root/'work',info.filename)
            if info.is_dir():continue
            if info.filename.lower().endswith('.dem'):
                if info.file_size>config['max_demo_bytes'] or info.flag_bits&1 or (info.external_attr>>16)&0o170000==0o120000:raise ValueError('Unsafe/encrypted/oversized DEM member')
                with z.open(info) as src:
                    store_demo(root,db,member.name+'|'+info.filename,src,info.file_size,
                        dict(tar_member=member.name,demo_member=info.filename,zip_crc32=f'{info.CRC:08x}',zip_crc_verified=True,
                             source_parts=[p['record_id'] for p in parts]),config['reserve_bytes'],budget=config.get('_budget'),selection=config.get('_selection'))
                n+=1
            elif info.filename.lower().endswith(('.zip','.7z','.rar','.tar','.zst')):unseen.append(info.filename)
    status='unexamined_container' if unseen else 'zip_inspected'
    detail=json.dumps(dict(dem_members=n,nested_containers=unseen))
    db.execute('INSERT OR REPLACE INTO members VALUES(?,?,?,?)',(member.name,member.size,status,detail));db.commit()


def extract_repository(config,stop=None):
    root=Path(config['root']);source=Path(config['artifact']['path']);dest=root/'repository'
    receipt=root/'repository-extraction.json'
    if receipt.exists() and json.loads(receipt.read_text())['status']=='complete':return
    prefix='home2/data1/J.Zhang/XGuardian/XGuardian/'
    expanded=0;count=0
    with zipfile.ZipFile(source) as z:
        if sum(x.file_size for x in z.infolist())>config['max_artifact_expanded_bytes']:raise ValueError('Artifact expansion budget exceeded')
        for info in z.infolist():
            if stop is not None and stop.is_set():raise InterruptedError('Repository extraction stopped')
            if info.filename==prefix.rstrip('/') or info.filename in ['home2/','home2']:continue
            name=info.filename[len(prefix):] if info.filename.startswith(prefix) else '_original_layout/'+info.filename
            target=safe_target(dest,name)
            if info.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            if info.flag_bits&1 or (info.external_attr>>16)&0o170000==0o120000:raise ValueError('Artifact encrypted/symlink member rejected')
            check_space(root/'work',info.file_size,config['reserve_bytes'])
            target.parent.mkdir(parents=True,exist_ok=True)
            # For interrupted extraction, validate existing files by ZIP CRC before skipping.
            if target.exists() and target.stat().st_size==info.file_size:
                import zlib
                crc=0
                with target.open('rb') as f:
                    while b:=f.read(1024*1024):crc=zlib.crc32(b,crc)
                if crc==info.CRC:expanded+=info.file_size;count+=1;continue
            tmp=target.with_suffix(target.suffix+'.extracting')
            with z.open(info) as src,tmp.open('wb') as out:
                while b:=src.read(1024*1024):
                    if stop is not None and stop.is_set():raise InterruptedError('Repository extraction stopped')
                    out.write(b)
            if tmp.stat().st_size!=info.file_size:raise ValueError('Incomplete artifact member')
            tmp.replace(target);expanded+=info.file_size;count+=1
            if count%500==0:atomic_json(receipt,dict(status='extracting',files=count,expanded_bytes=expanded,updated_at=now()))
    atomic_json(receipt,dict(status='complete',files=count,expanded_bytes=expanded,source_sha256=sha256(source),
        original_prefix_removed=prefix,downloaded_code_executed=False,updated_at=now()))


def status(config,persist=True):
    root=Path(config['root']);assets=[config['artifact']]+config['parts'];total=sum(a['size'] for a in assets)
    downloaded=sum(min(Path(a['path']).stat().st_size,a['size']) if Path(a['path']).exists() else 0 for a in assets)
    verified=sum(Path(a['path']+'.verified.json').exists() for a in assets)
    result=dict(updated_at=now(),downloaded_bytes=downloaded,total_download_bytes=total,
        download_percent=100*downloaded/total,verified_assets=verified,asset_count=len(assets))
    for name,file in [('scan','scan-status.json'),('versions','versions.json'),('repository','repository-extraction.json')]:
        p=root/file
        if p.exists():
            try:result[name]=json.loads(p.read_text(encoding='utf-8'))
            except (OSError,ValueError):pass
    if persist:atomic_json(root/'progress.json',result)
    return result


def seed_pilot(config):
    root=Path(config['root']);db=database(root)
    source=Path('data/full_demo_pilot/manifest.jsonl')
    if source.exists():
        for line in source.read_text(encoding='utf-8').splitlines():
            r=json.loads(line);key=r['tar_member']+'|'+r['demo_member']
            if db.execute('SELECT 1 FROM demos WHERE source_key=?',(key,)).fetchone():continue
            with Path(r['demo_path']).open('rb') as src:
                store_demo(root,db,key,src,r['demo_bytes'],dict(tar_member=r['tar_member'],demo_member=r['demo_member'],
                    pilot_demo_sha256=r['demo_sha256'],zip_crc_verified=r['zip_crc_verified'],reused_existing_pilot=True),config['reserve_bytes'])
            db.execute('INSERT OR REPLACE INTO members VALUES(?,?,?,?)',(r['tar_member'],r['zip_bytes'],'zip_inspected','complete pilot member reused'));db.commit()
    export_inventory(root,db);db.close()


def seed_cached_prefix(config):
    asset=config['parts'][0];dest=Path(asset['path']);dest.parent.mkdir(parents=True,exist_ok=True)
    offset=dest.stat().st_size if dest.exists() else 0
    cache=Path('data/cache/ranges')/hashlib.sha256(asset['url'].encode()).hexdigest()
    chunk=16*1024*1024
    with dest.open('ab') as out:
        while True:
            path=cache/f'{offset}-{offset+chunk-1}.bin';receipt=path.with_suffix('.json')
            if not path.exists() or not receipt.exists():break
            if path.stat().st_size!=chunk or sha256(path)!=json.loads(receipt.read_text())['sha256']:break
            with path.open('rb') as src:shutil.copyfileobj(src,out,1024*1024)
            offset+=chunk
    logging.info('Part001 contiguous existing prefix: %d bytes',offset)


def run(config):
    root=Path(config['root']);root.mkdir(parents=True,exist_ok=True);(root/'work').mkdir(exist_ok=True)
    if (root/'STOP.request').exists():raise RuntimeError('Remove STOP.request only when you want to resume')
    stop=threading.Event();lock=root/'run.lock'
    # File lock is tied to this process and released automatically after crashes.
    import msvcrt
    with lock.open('a+b') as handle:
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        seed_pilot(config)
        seed_cached_prefix(config)
        atomic_json(root/'job.json',dict(pid=os.getpid(),status='running',started_at=now(),config=config))
        assets=[config['artifact']]+config['parts']
        try:
            with ThreadPoolExecutor(max_workers=config['download_workers']) as pool,ThreadPoolExecutor(max_workers=2) as scan_pool:
                try:
                    jobs={pool.submit(download_asset,a,stop,config['archive_reserve_bytes'],config['download_chunk_bytes']):a for a in assets}
                    scan=scan_pool.submit(scan_raw,config,stop);repo=None
                    while True:
                        if (root/'STOP.request').exists():raise InterruptedError('User stop file detected')
                        for future in jobs:
                            if future.done():future.result()
                        artifact_job=next(f for f,a in jobs.items() if a==config['artifact'])
                        if artifact_job.done() and repo is None:repo=scan_pool.submit(extract_repository,config,stop)
                        if scan.done():scan.result()
                        if repo is not None and repo.done():repo.result()
                        status(config)
                        if all(f.done() for f in jobs) and scan.done() and repo is not None and repo.done():break
                        time.sleep(2)
                except BaseException:
                    stop.set()
                    raise
        except BaseException as e:
            stop.set();atomic_json(root/'job.json',dict(pid=os.getpid(),status='stopped' if isinstance(e,(InterruptedError,KeyboardInterrupt)) else 'failed',error=str(e),updated_at=now()));raise
        final=status(config)
        full_census=final['versions']['scan_complete'] and final['versions']['unexamined_containers']==0 and not any(v['patch_version']=='unknown' for v in final['versions']['versions'])
        atomic_json(root/'job.json',dict(pid=os.getpid(),status='complete' if full_census else 'download_complete_census_requires_review',
            version_census_complete=full_census,updated_at=now(),result=final))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('stage',choices=['plan','seed','run','status'])
    p.add_argument('--config',default='configs/xguardian-complete.json');args=p.parse_args()
    config=json.loads(Path(args.config).read_text(encoding='utf-8'));root=Path(config['root']);root.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[logging.StreamHandler(),logging.FileHandler(root/'collection.log',encoding='utf-8')])
    if args.stage=='plan':
        allocations={}
        for asset in [config['artifact']]+config['parts']:
            anchor=Path(asset['path']).anchor;allocations[anchor]=allocations.get(anchor,0)+asset['size']
        print(json.dumps(dict(download_bytes=sum(allocations.values()),archive_allocations=allocations,
            artifact_expanded_limit=config['max_artifact_expanded_bytes'],dem_expanded_size='unknown; guarded by reserve checks',config=config),indent=2))
    elif args.stage=='seed':seed_pilot(config);print(json.dumps(status(config)))
    elif args.stage=='status':print(json.dumps(status(config,persist=False),indent=2))
    else:run(config)


if __name__=='__main__':main()
