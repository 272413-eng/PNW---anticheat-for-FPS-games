"""Sequential, resumable XGuardian DEM acquisition with a total on-disk budget.

No 22 GB code/experiment artifact is downloaded. All new files stay in one
configured directory on C:. Compressed prefixes are retained for local replay
on resume, so a 300 GB budget produces a partial collection, not the full raw set.
"""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import time
import urllib.error
import urllib.request
from .acquire import atomic_json,sha256
from .xguardian_collection import database,export_inventory,now,scan_raw,safe_target
from .xguardian_selection import SampleComplete


class DiskLimitReached(Exception):pass
class TransferLimitReached(Exception):pass


def directory_bytes(root,volatile=False):
    total=0
    for parent,dirs,files in os.walk(root,followlinks=False):
        file_names=set(files)
        for name in dirs+files:
            path=Path(parent)/name
            # Python 3.11 has no Path.is_junction(); Windows reparse attributes cover junctions too.
            info=None
            for attempt in range(3):
                try:info=path.lstat();break
                except FileNotFoundError:
                    if volatile:break
                    raise
                except PermissionError:
                    # Windows can briefly deny metadata access to a file pending
                    # deletion. Retry; persistent access failures remain fatal.
                    if not volatile or attempt==2:raise
                    time.sleep(.01)
            if info is None:continue
            if getattr(info,'st_file_attributes',0)&0x400 or stat.S_ISLNK(info.st_mode):
                raise ValueError(f'Links/junctions are not allowed in the managed directory: {path}')
            if name in file_names:total+=info.st_size
    return total


class DiskBudget:
    """Single-thread budget with reservations for not-yet-written ZIP/DEM bytes.

    Recount actual files on each allocation, including SQLite, WAL, reports,
    logs, existing partial downloads and temporary files. Keep control headroom
    within the configured limit, plus an independent free-space reserve.
    """
    def __init__(self,root,limit,control_headroom=64*1024*1024,free_reserve=20_000_000_000):
        self.root=Path(root).resolve();self.limit=limit;self.headroom=control_headroom
        self.free_reserve=free_reserve;self.reserved=0
        if limit<=control_headroom:raise ValueError('Disk limit must exceed control headroom')

    def check(self,extra,control=False):
        used=directory_bytes(self.root);ceiling=self.limit if control else self.limit-self.headroom
        if used+self.reserved+extra>ceiling:
            raise DiskLimitReached(f'Disk budget reached: used={used}, reserved={self.reserved}, needed={extra}, limit={self.limit}')
        if shutil.disk_usage(self.root).free<self.free_reserve+self.reserved+extra:
            raise DiskLimitReached('Free-space reserve on the output volume reached')

    @contextmanager
    def reserve(self,size):
        self.check(size);self.reserved+=size
        class Reservation:
            remaining=size
            def consume(token,n):
                if n<0 or n>token.remaining:raise ValueError('Reservation overflow')
                token.remaining-=n;self.reserved-=n
        token=Reservation()
        try:yield token
        finally:self.reserved-=token.remaining


class PullParts(io.RawIOBase):
    """Fetch exact ranges only when the decompressor needs them, never in advance.

    Downloaded prefixes remain on disk. Complete parts are checked against the
    publisher MD5 before bytes from their final range are supplied to the scanner.
    """
    def __init__(self,config,budget,stop,max_transfer=None):
        self.config=config;self.parts=config['parts'];self.budget=budget;self.stop=stop
        self.stop_file=Path(config['root'])/'STOP.request';self.position=0
        self.ends=[];total=0
        for part in self.parts:total+=part['size'];self.ends.append(total)
        self.transferred=0;self.max_transfer=max_transfer;self.reused=0
        self.checked={};self.last_progress=time.monotonic()

    def readable(self):return True
    def readinto(self,buffer):
        data=self.read(len(buffer));buffer[:len(data)]=data;return len(data)

    def stopped(self):
        if self.stop.is_set() or self.stop_file.exists():raise InterruptedError('User requested stop')

    def verify(self,part):
        path=Path(part['path']);receipt=path.with_suffix(path.suffix+'.verified.json')
        if path.stat().st_size!=part['size']:return
        expected=part['checksum'].split(':',1)[1]
        stamp=path.stat().st_mtime_ns
        if self.checked.get(str(path))==stamp:return
        if receipt.exists():
            previous=json.loads(receipt.read_text(encoding='utf-8'))
            if previous.get('publisher_md5')==expected and previous.get('mtime_ns')==stamp:
                self.checked[str(path)]=stamp;return
        md5=hashlib.md5();sha=hashlib.sha256()
        with path.open('rb') as src:
            while b:=src.read(8*1024*1024):self.stopped();md5.update(b);sha.update(b)
        if md5.hexdigest()!=expected:raise ValueError(f'Publisher MD5 mismatch; original retained: {path}')
        self.budget.check(65536,control=True)
        atomic_json(receipt,dict(publisher_md5=expected,sha256=sha.hexdigest(),bytes=part['size'],
            mtime_ns=path.stat().st_mtime_ns,verified_at=now()))
        self.checked[str(path)]=stamp

    def reuse_cached_range(self,part,offset):
        cache_root=Path(self.config['existing_range_cache'])
        block=16*1024*1024
        path=cache_root/hashlib.sha256(part['url'].encode()).hexdigest()/f'{offset}-{offset+block-1}.bin'
        receipt=path.with_suffix('.json')
        if not path.exists() or not receipt.exists() or offset+block>part['size']:return False
        if self.config.get('max_source_bytes') is not None and self.source_bytes()+block>self.config['max_source_bytes']:return False
        saved=json.loads(receipt.read_text(encoding='utf-8'))
        if path.stat().st_size!=block or sha256(path)!=saved.get('sha256'):raise ValueError('Existing range cache checksum mismatch')
        self.budget.check(block)
        with path.open('rb') as src,Path(part['path']).open('ab') as out:
            while b:=src.read(1024*1024):self.stopped();out.write(b)
        self.reused+=block;return True

    def source_bytes(self):
        return sum(Path(p['path']).stat().st_size if Path(p['path']).exists() else 0 for p in self.parts)

    def fetch(self,part):
        path=Path(part['path']);path.parent.mkdir(parents=True,exist_ok=True)
        for attempt in range(8):
            self.stopped();offset=path.stat().st_size if path.exists() else 0
            if offset>=part['size']:return
            if self.reuse_cached_range(part,offset):return
            count=min(self.config['download_chunk_bytes'],part['size']-offset)
            if self.config.get('max_source_bytes') is not None:
                count=min(count,self.config['max_source_bytes']-self.source_bytes())
                if count<=0:raise TransferLimitReached('Maximum retained source-prefix bytes reached')
            if self.max_transfer is not None:
                count=min(count,self.max_transfer-self.transferred)
                if count<=0:raise TransferLimitReached('Configured new-network-transfer limit reached')
            self.budget.check(count)
            end=offset+count-1
            try:
                request=urllib.request.Request(part['url'],headers={'Range':f'bytes={offset}-{end}','Accept-Encoding':'identity'})
                with urllib.request.urlopen(request,timeout=45) as response:
                    if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {offset}-{end}/{part["size"]}':
                        raise ValueError('Server did not honor exact HTTP Range; full-response fallback is prohibited')
                    with path.open('ab') as out:
                        remaining=count
                        while remaining:
                            self.stopped();b=response.read(min(1024*1024,remaining))
                            if not b:raise OSError('Truncated HTTP range; prefix retained for resume')
                            out.write(b);remaining-=len(b);self.transferred+=len(b)
                return
            except (InterruptedError,DiskLimitReached,TransferLimitReached,ValueError):raise
            except (OSError,urllib.error.HTTPError) as error:
                if attempt==7:raise
                delay=min(30,2**attempt)
                if isinstance(error,urllib.error.HTTPError) and error.code==429:
                    try:delay=max(delay,min(60,int(error.headers.get('Retry-After','30'))))
                    except ValueError:pass
                logging.warning('Download retry %s: %s',part['name'],type(error).__name__)
                if self.stop.wait(delay):self.stopped()

    def read(self,n=-1):
        if n<0:raise ValueError('Unbounded compressed read prohibited')
        if not n or self.position==self.ends[-1]:return b''
        self.stopped()
        import bisect
        index=bisect.bisect_right(self.ends,self.position);part=self.parts[index]
        base=0 if index==0 else self.ends[index-1];offset=self.position-base;path=Path(part['path'])
        available=path.stat().st_size if path.exists() else 0
        if available>part['size']:raise ValueError('Existing source part exceeds published size')
        if offset>=available:
            self.fetch(part);available=path.stat().st_size
        if available==part['size']:self.verify(part)
        with path.open('rb') as src:src.seek(offset);data=src.read(min(n,available-offset,part['size']-offset))
        if not data:raise OSError('Unexpected missing compressed source bytes')
        self.position+=len(data)
        if time.monotonic()-self.last_progress>=10:
            progress=snapshot(self.config,self.budget,self,'running');self.last_progress=time.monotonic()
            logging.info('Stored %.2f / %.2f GB; compressed source %.2f GB',
                progress['directory_bytes']/1e9,self.budget.limit/1e9,progress['compressed_bytes_on_disk']/1e9)
        return data


def validate_config(config):
    root=Path(config['root']).resolve()
    if os.name=='nt' and root.drive.upper()!='C:':raise ValueError('This configuration must write only to drive C:')
    cache=Path(config['existing_range_cache']).resolve()
    if os.name=='nt' and cache.drive.upper()!='C:':raise ValueError('Existing range cache must also be on C:')
    if config['disk_limit_bytes']>300_000_000_000:raise ValueError('Maximum allowed disk budget is 300 GB (decimal)')
    if config['control_headroom_bytes']<1024*1024 or config['disk_limit_bytes']<=config['control_headroom_bytes']:
        raise ValueError('Budget must leave at least 1 MiB for control files')
    if config['download_chunk_bytes']<=0 or config['reserve_bytes']<0:raise ValueError('Invalid chunk size/free-space reserve')
    for part in config['parts']:
        path=Path(part['path']).resolve()
        if not path.is_relative_to(root/'archives'):raise ValueError('Source archive path escapes managed archives directory')
        if part['size']<=0 or not re.fullmatch(r'md5:[0-9a-f]{32}',part['checksum']):raise ValueError('Invalid publisher size/checksum')
    if not config['parts'] or [p['part'] for p in config['parts']]!=list(range(1,len(config['parts'])+1)):
        raise ValueError('Source parts must be in contiguous numeric order')
    return root


def clean_incomplete_work(root):
    # Delete only this pipeline's named temporary files, never directories or user filenames.
    work=root/'work'
    if not work.exists():return
    for path in work.iterdir():
        if re.fullmatch(r'(container-[0-9a-f]{64}\.zip|(?:direct-)?[0-9a-f]{64}\.dem\.part)',path.name):
            target=safe_target(work,path.name)
            if target.is_file():target.unlink()


def snapshot(config,budget,raw,status,error=None):
    root=Path(config['root']);budget.check(1024*1024,control=True)
    original=sum(min(Path(p['path']).stat().st_size,p['size']) if Path(p['path']).exists() else 0 for p in config['parts'])
    value=dict(status=status,updated_at=now(),pid=os.getpid(),root=root.as_posix(),error=error,
        disk_limit_bytes=budget.limit,directory_bytes=directory_bytes(root),reserved_bytes=budget.reserved,
        compressed_bytes_on_disk=original,raw_collection_bytes=sum(p['size'] for p in config['parts']),
        new_transfer_bytes_this_run=raw.transferred,reused_cache_bytes_this_run=raw.reused,
        compressed_position=raw.position,complete_source_parts=sum(Path(p['path']+'.verified.json').exists() for p in config['parts']),
        collection_complete=status=='complete',
        note='Disk limit includes archives, DEMs, temporary files and reports in this directory; not a RAM or network-transfer limit.')
    atomic_json(root/'job.json',value);return value


def run(config,max_transfer=None,resume=False,selection=None):
    root=validate_config(config);root.mkdir(parents=True,exist_ok=True);(root/'work').mkdir(exist_ok=True)
    import msvcrt
    with (root/'run.lock').open('a+b') as lock:
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        if (root/'STOP.request').exists():
            if not resume:raise RuntimeError('Stop requested; use resume explicitly to continue')
            (root/'STOP.request').unlink()
        clean_incomplete_work(root)
        budget=DiskBudget(root,config['disk_limit_bytes'],config['control_headroom_bytes'],config['reserve_bytes'])
        budget.check(0)
        stop=threading.Event();raw=PullParts(config,budget,stop,max_transfer)
        runtime=dict(config,_budget=budget,_raw_reader=raw,_selection=selection)
        snapshot(config,budget,raw,'running')
        status='failed';error=None
        try:
            db=database(root)
            try:
                for path,digest in db.execute('SELECT DISTINCT path,sha256 FROM demos'):
                    target=Path(path).resolve()
                    if not target.is_relative_to(root/'demos'):raise ValueError('Inventory DEM path escapes managed directory')
                    if not target.exists() or sha256(target)!=digest:raise ValueError(f'Existing DEM checksum mismatch/missing; file retained: {target}')
                if selection is not None:selection.check(db)
            finally:db.close()
            scan_raw(runtime,stop)
            # Verify any complete cached parts not encountered because the outer TAR ended early.
            for part in config['parts']:
                if Path(part['path']).exists() and Path(part['path']).stat().st_size==part['size']:raw.verify(part)
            status='complete'
        except SampleComplete as e:status='sample_complete';error=None
        except DiskLimitReached as e:status='disk_limit_reached';error=str(e)
        except TransferLimitReached as e:status='transfer_limit_reached';error=str(e)
        except (InterruptedError,KeyboardInterrupt) as e:status='stopped';error=str(e)
        except Exception as e:status='failed';error=str(e);logging.exception('Acquisition failed; files retained')
        finally:
            stop.set()
            db=database(root)
            try:export_inventory(root,db,status=='complete',force_manifest=True,budget=budget)
            finally:db.close()
            if status=='complete':
                census=json.loads((root/'versions.json').read_text(encoding='utf-8'))
                if census['unexamined_containers'] or any(v['patch_version']=='unknown' for v in census['versions']):status='source_scanned_requires_review'
            if status not in ('complete','source_scanned_requires_review'):
                previous=root/'scan-status.json'
                info=json.loads(previous.read_text(encoding='utf-8')) if previous.exists() else {}
                budget.check(65536,control=True)
                atomic_json(previous,dict(info,status='partial',stop_reason=status,compressed_position=raw.position,updated_at=now()))
            result=snapshot(config,budget,raw,status,error)
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','run','resume','status','stop'])
    parser.add_argument('--config',default='configs/xguardian-c-300gb.json')
    parser.add_argument('--max-download-gb',type=float,default=None,help='Optional additional NEW transfer limit per run; 0 uses local cache only')
    args=parser.parse_args();config=json.loads(Path(args.config).read_text(encoding='utf-8'));root=validate_config(config)
    if args.action=='plan':
        print(json.dumps(dict(root=str(root),disk_limit_bytes=config['disk_limit_bytes'],
            raw_collection_bytes=sum(p['size'] for p in config['parts']),
            existing_directory_bytes=directory_bytes(root) if root.exists() else 0,
            full_collection_fits=False,artifact_zip_downloaded=False,config=config),indent=2));return
    if args.action=='status':
        result=json.loads((root/'job.json').read_text(encoding='utf-8')) if (root/'job.json').exists() else dict(status='not_started')
        result['directory_bytes_now']=directory_bytes(root) if root.exists() else 0
        if (root/'versions.json').exists():result['versions']=json.loads((root/'versions.json').read_text(encoding='utf-8'))
        print(json.dumps(result,indent=2));return
    if args.action=='stop':
        root.mkdir(parents=True,exist_ok=True);(root/'STOP.request').touch();print('Stop requested; completed DEMs and downloaded prefixes will be retained.');return
    if args.max_download_gb is not None and args.max_download_gb<0:parser.error('Transfer limit cannot be negative')
    root.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[logging.StreamHandler(),logging.FileHandler(root/'collection.log',encoding='utf-8')])
    result=run(config,None if args.max_download_gb is None else int(args.max_download_gb*1_000_000_000),args.action=='resume')
    print(json.dumps(result,indent=2))
    if result['status']!='complete':raise SystemExit(2 if result['status']!='failed' else 1)


if __name__=='__main__':main()
