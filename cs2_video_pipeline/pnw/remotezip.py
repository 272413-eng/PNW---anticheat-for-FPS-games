"""Read selected ZIP/ZIP64 members over verified, bounded HTTP ranges."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import time
import urllib.request
import zipfile
from .acquire import atomic_json, sha256


class RangeReader:
    def __init__(self, url, size, budget=96_000_000, cache='data/cache/ranges'):
        self.url, self.size, self.budget = url, size, budget
        self.pos = self.transferred = 0
        self.cache = Path(cache)/hashlib.sha256(url.encode()).hexdigest()
        self.cache.mkdir(parents=True, exist_ok=True)
        self.requests = []

    def tell(self): return self.pos
    def seekable(self): return True

    def seek(self, offset, whence=0):
        position = offset if whence == 0 else self.pos+offset if whence == 1 else self.size+offset if whence == 2 else -1
        if not 0 <= position <= self.size:
            raise ValueError('Invalid archive seek')
        self.pos = position
        return self.pos

    def read(self, n=-1):
        n = self.size-self.pos if n < 0 else min(n,self.size-self.pos)
        if n == 0: return b''
        start, end = self.pos, self.pos+n-1
        cache = self.cache/f'{start}-{end}.bin'
        receipt = cache.with_suffix('.json')
        if cache.exists() and receipt.exists() and cache.stat().st_size == n and sha256(cache) == json.loads(receipt.read_text(encoding='utf-8'))['sha256']:
            data=cache.read_bytes()
            self.requests.append(dict(start=start,end=end,cache_hit=True,sha256=sha256(cache)))
        else:
            # Never let a server ignoring Range turn a small request into a full download.
            if n > self.budget-self.transferred:
                raise ValueError('Remote ZIP transfer budget exceeded')
            for attempt in range(3):
                try:
                    req=urllib.request.Request(self.url,headers={'Range':f'bytes={start}-{end}','Accept-Encoding':'identity'})
                    with urllib.request.urlopen(req, timeout=60) as r:
                        if r.status != 206 or r.headers.get('Content-Range') != f'bytes {start}-{end}/{self.size}':
                            raise ValueError('Server did not honor exact HTTP Range')
                        chunks=[]
                        remaining=n
                        while remaining:
                            if self.transferred >= self.budget:
                                raise ValueError('Remote ZIP transfer budget exceeded')
                            b=r.read(min(256*1024,remaining,self.budget-self.transferred))
                            if not b: raise ValueError('Truncated range response')
                            self.transferred += len(b)
                            chunks.append(b);remaining-=len(b)
                        data=b''.join(chunks)
                    break
                except Exception:
                    if attempt == 2: raise
                    time.sleep(2**attempt)
            tmp=cache.with_suffix('.tmp');tmp.write_bytes(data);tmp.replace(cache)
            atomic_json(receipt,dict(url=self.url,start=start,end=end,archive_size=self.size,sha256=sha256(cache)))
            self.requests.append(dict(start=start,end=end,cache_hit=False,sha256=sha256(cache)))
        self.pos += n
        return data


def selected_extract(reader, members, out, max_bytes=2_000_000, max_files=20):
    """No code execution; reject traversal, symlinks, duplicates and excess expansion."""
    if len(members) != len(set(members)) or len(members)>max_files:
        raise ValueError('Duplicate member or member limit exceeded')
    root=Path(out).resolve()
    records=[]
    with zipfile.ZipFile(reader) as z:
        infos=[z.getinfo(name) for name in members]
        if sum(x.file_size for x in infos)>max_bytes:
            raise ValueError('Expanded member budget exceeded')
        for x in infos:
            target=(root/x.filename).resolve()
            if not target.is_relative_to(root) or x.is_dir() or (x.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Unsafe ZIP member')
        for x in infos:
            target=root/x.filename;target.parent.mkdir(parents=True,exist_ok=True)
            tmp=target.with_suffix(target.suffix+'.tmp')
            # zipfile checks CRC while reading, and streams decompression under a total cap.
            total=0
            with z.open(x) as src, tmp.open('wb') as dest:
                while b:=src.read(64*1024):
                    total+=len(b)
                    if total>x.file_size or total>max_bytes:raise ValueError('Expanded member budget exceeded')
                    dest.write(b)
            if total != x.file_size:raise ValueError('ZIP member size mismatch')
            tmp.replace(target)
            record=dict(member=x.filename,archive_url=reader.url,archive_size=reader.size,
                crc32=f'{x.CRC:08x}',compressed_bytes=x.compress_size,expanded_bytes=x.file_size,
                local_header_offset=x.header_offset,path=target.as_posix(),sha256=sha256(target),
                archive_full_checksum_verified=False)
            atomic_json(target.with_suffix(target.suffix+'.receipt.json'),record)
            records.append(record)
    return records


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['index','extract'])
    p.add_argument('--record',default='data/discovery/xguardian_artifacts.json')
    p.add_argument('--members',default='configs/xguardian-members.json')
    p.add_argument('--output',default='data/raw/xguardian-selected')
    p.add_argument('--budget',type=int,default=96_000_000)
    a=p.parse_args()
    record=json.loads(Path(a.record).read_text(encoding='utf-8'))
    asset=next(x for x in record['files'] if x['key'].endswith('.zip'))
    reader=RangeReader(asset['links']['self'],asset['size'],a.budget)
    if a.stage=='index':
        with zipfile.ZipFile(reader) as z:
            selected=[dict(name=x.filename,size=x.file_size,compressed=x.compress_size) for x in z.infolist()
                if any(t in PurePosixPath(x.filename).name.lower() for t in ['readme','cheaterlist','license'])]
            result=dict(archive_url=reader.url,archive_size=reader.size,files=len(z.infolist()),
                expanded_total_bytes=sum(x.file_size for x in z.infolist()),selected=selected,
                central_directory_inspected=True,archive_full_checksum_verified=False)
        atomic_json('data/discovery/xguardian-zip-index.json',result)
    else:
        members=json.loads(Path(a.members).read_text(encoding='utf-8'))
        result=selected_extract(reader,members,a.output)
        atomic_json('data/reports/xguardian-selected.json',result)
    atomic_json('data/reports/xguardian-range-'+a.stage+'.json',dict(transferred_bytes=reader.transferred,
        budget=a.budget,requests=reader.requests))
    print(json.dumps(dict(transferred_bytes=reader.transferred,result=result),ensure_ascii=True)[:18000])


if __name__=='__main__':main()
