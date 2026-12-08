"""Pilot of four complete XGuardian DEM members, streamed from the first raw part."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import importlib.metadata
import io
import json
import logging
from pathlib import Path
import shutil
import tarfile
import zipfile
import zstandard
from .acquire import atomic_json,sha256
from .core import read_jsonl,write_jsonl
from .remotezip import RangeReader


class ChunkStream(io.RawIOBase):
    """Sequential bounded reader: amortize small decompressor reads into cached ranges."""
    def __init__(self,reader,chunk_bytes=16*1024*1024):
        self.reader=reader;self.chunk_bytes=chunk_bytes;self.buffer=b'';self.cursor=0
    def readable(self):return True
    def read(self,n=-1):
        if n<0:raise ValueError('Unbounded source read prohibited')
        result=[]
        while n:
            if self.cursor==len(self.buffer):
                if self.reader.tell()==self.reader.size:break
                self.buffer=self.reader.read(min(self.chunk_bytes,self.reader.size-self.reader.tell()))
                self.cursor=0
            count=min(n,len(self.buffer)-self.cursor)
            result.append(self.buffer[self.cursor:self.cursor+count]);self.cursor+=count;n-=count
        return b''.join(result)
    def readinto(self,b):
        data=self.read(len(b));b[:len(data)]=data;return len(data)


def safe_member(name):
    # Source names are provenance only; output uses basenames after explicit safety check.
    if '\\' in name or name.startswith('/') or ':' in name or '..' in Path(name).parts:
        raise ValueError('Unsafe member path')
    return Path(name).name


def acquire(config):
    root=Path(config['output']);root.mkdir(parents=True,exist_ok=True)
    manifest=root/'manifest.jsonl'
    if manifest.exists():
        rows=read_jsonl(manifest)
        if len(rows)==config['count'] and all(Path(r['demo_path']).exists() and sha256(r['demo_path'])==r['demo_sha256']
                and Path(r['zip_path']).exists() and sha256(r['zip_path'])==r['zip_sha256'] for r in rows):
            logging.info('Complete DEM pilot cache hit: %d files',len(rows))
            return rows
    reader=RangeReader(config['url'],config['part_size'],config['max_transfer_bytes'])
    prefix=reader.read(32)
    frame=zstandard.get_frame_parameters(prefix)
    if frame.window_size>config['max_zstd_window_bytes']:
        raise ValueError('Source Zstandard window exceeds memory budget')
    reader.seek(0)
    stream=ChunkStream(reader,config['chunk_bytes'])
    # The actual source frame declares a 1 GiB window. Limit is explicit, not unbounded.
    dec=zstandard.ZstdDecompressor(max_window_size=config['max_zstd_window_bytes']).stream_reader(stream)
    rows=[];scanned=[];expanded=0
    try:
        with tarfile.open(fileobj=dec,mode='r|') as tar:
            for member in tar:
                if len(scanned)>=config['max_tar_members']:raise ValueError('TAR scan member budget exceeded')
                scanned.append(dict(name=member.name,size=member.size,type=member.type.decode('ascii','replace')))
                expanded+=member.size
                if expanded>config['max_tar_expanded_bytes']:raise ValueError('TAR expanded scan budget exceeded')
                if not member.isfile() or not member.name.lower().endswith('.zip'):continue
                basename=safe_member(member.name)
                if member.size>config['max_zip_bytes']:raise ValueError('ZIP member budget exceeded')
                dest=root/'archives'/basename;dest.parent.mkdir(parents=True,exist_ok=True)
                if not dest.exists() or dest.stat().st_size!=member.size:
                    tmp=dest.with_suffix('.zip.part')
                    with tar.extractfile(member) as src,tmp.open('wb') as out:shutil.copyfileobj(src,out,1024*1024)
                    if tmp.stat().st_size!=member.size:raise ValueError('Truncated TAR member')
                    tmp.replace(dest)
                with zipfile.ZipFile(dest) as z:
                    demos=[x for x in z.infolist() if x.filename.lower().endswith('.dem') and not x.is_dir()]
                    if not demos:continue
                    if len(z.infolist())>config['max_zip_members']:raise ValueError('Too many ZIP members')
                    for info in demos:
                        name=safe_member(info.filename)
                        if (info.external_attr>>16)&0o170000==0o120000:raise ValueError('DEM symlink rejected')
                        if info.file_size>config['max_demo_bytes']:raise ValueError('Expanded DEM budget exceeded')
                        demo=root/'demos'/dest.stem/name;demo.parent.mkdir(parents=True,exist_ok=True)
                        tmp=demo.with_suffix('.dem.part')
                        total=0
                        with z.open(info) as src,tmp.open('wb') as out:
                            while b:=src.read(1024*1024):
                                total+=len(b)
                                if total>info.file_size:raise ValueError('DEM expansion exceeded declared size')
                                out.write(b)
                        if total!=info.file_size:raise ValueError('Truncated DEM member')
                        with tmp.open('rb') as f:
                            if f.read(8)!=b'PBDEMS2\x00':raise ValueError('Not a CS2 demo')
                        tmp.replace(demo)
                        row=dict(schema_version='0.1.0',record_type='full_demo',source='xguardian_raw',
                            source_record_id='zenodo:17838584',source_revision='zenodo:17838584:part001',
                            source_url=config['url'],source_part_size=config['part_size'],
                            source_part_checksum=config['publisher_part_checksum'],source_part_full_checksum_verified=False,
                            retrieved_at=datetime.now(timezone.utc).isoformat(),tar_member=member.name,tar_offset=member.offset_data,
                            zip_path=dest.as_posix(),zip_bytes=member.size,zip_sha256=sha256(dest),
                            demo_member=info.filename,demo_path=demo.as_posix(),demo_bytes=info.file_size,
                            demo_sha256=sha256(demo),demo_crc32=f'{info.CRC:08x}',zip_crc_verified=True,
                            extraction_scope='entire_original_demo_member_no_clipping',match_id=dest.stem,
                            label='unlabeled',cheat_types=[],label_scope=None,evidence_type='none',evidence_ref=None,
                            verification_status='not_applicable',source_category_path=member.name,
                            label_note='Archive category is not a player or interval annotation; no cheaterlist joined.',
                            license_ref='https://zenodo.org/records/17838584',usage_status='local_research_review_Valve_and_record_terms',
                            rendered=False)
                        rows.append(row)
                        logging.info('Extracted complete demo %d/%d: %s (%d bytes)',len(rows),config['count'],demo,info.file_size)
                        atomic_json(root/'acquisition-progress.json',dict(demos=rows,scanned=scanned,
                            transferred_bytes=reader.transferred,source_prefix_end=reader.tell()))
                        if len(rows)==config['count']:break
                if len(rows)==config['count']:break
        if len(rows)!=config['count']:raise ValueError('Source prefix did not yield requested DEM count')
        if len({r['demo_sha256'] for r in rows})!=len(rows):raise ValueError('Duplicate full DEMs')
        write_jsonl(manifest,rows)
        return rows
    finally:
        dec.close()
        atomic_json(root/'range-report.json',dict(transferred_bytes=reader.transferred,source_prefix_end=reader.tell(),
            partial_source_stream=True,zstd_end_of_frame_checksum_verified=False,requests=reader.requests,scanned=scanned))


def validate(rows,output,manifest_path='data/full_demo_pilot/manifest.jsonl'):
    from demoparser2 import DemoParser
    from .demo_framing import inspect_demo
    from jsonschema import Draft202012Validator
    schema=json.loads(Path('configs/full-demo.schema.json').read_text(encoding='utf-8'))
    validator=Draft202012Validator(schema)
    results=[]
    for row in rows:
        demo=Path(row['demo_path'])
        if sha256(demo)!=row['demo_sha256']:raise ValueError('DEM checksum mismatch')
        if demo.stat().st_size!=row['demo_bytes'] or sha256(row['zip_path'])!=row['zip_sha256']:
            raise ValueError('Source ZIP checksum or DEM size mismatch')
        framing=inspect_demo(demo)
        parser=DemoParser(str(demo))
        header=dict(sorted(parser.parse_header().items()))
        out=Path(output)/row['demo_sha256'][:20];out.mkdir(parents=True,exist_ok=True)
        events=sorted(parser.parse_events(['round_start','round_end','player_death','weapon_fire','player_hurt']),key=lambda x:x[0])
        counts={};files=[];min_tick=None;max_tick=None
        for name,df in events:
            df=df.reindex(sorted(df.columns),axis=1)
            path=out/(name+'.parquet');df.to_parquet(path,index=False)
            counts[name]=len(df);files.append(dict(path=path.as_posix(),sha256=sha256(path)))
            if 'tick' in df and len(df):
                lo,hi=int(df['tick'].min()),int(df['tick'].max())
                min_tick=lo if min_tick is None else min(min_tick,lo)
                max_tick=hi if max_tick is None else max(max_tick,hi)
        if counts.get('round_end',0)<1:raise ValueError('No completed rounds found')
        result=dict(demo_path=demo.as_posix(),demo_sha256=row['demo_sha256'],header=header,event_counts=counts,
            min_event_tick=min_tick,max_event_tick=max_tick,files=files,parse_success=True,
            entire_member_extracted=True,recording_framing=framing,
            playback_seconds=framing['file_info']['playback_seconds'],
            match_completion_status='recording_terminal_Stop_and_FileInfo_verified; competitive_match_outcome_not_asserted',
            parser_version=importlib.metadata.version('demoparser2'),rendered=False)
        atomic_json(out/'parse-report.json',result)
        results.append(result)
        row.update(validation_report=(out/'parse-report.json').as_posix(),validation_report_sha256=sha256(out/'parse-report.json'),
            playback_seconds=result['playback_seconds'],map=header.get('map_name'),game_build=header.get('patch_version'),
            event_counts=counts,recording_complete=True,parse_success=True)
        validator.validate(row)
        logging.info('Parsed full demo %s: %s',demo.name,counts)
    atomic_json('data/reports/full-demo-validation.json',results)
    write_jsonl(manifest_path,rows)
    atomic_json('data/reports/full-demo-summary.json',dict(demos=len(rows),
        demo_bytes=sum(r['demo_bytes'] for r in rows),zip_bytes=sum(r['zip_bytes'] for r in rows),
        recorded_seconds=sum(r['playback_seconds'] for r in rows),
        recorded_hours=sum(r['playback_seconds'] for r in rows)/3600,
        labels=dict(Counter(r['label'] for r in rows)),maps=dict(Counter(r['map'] for r in rows)),
        all_complete_recordings=all(r['recording_complete'] for r in rows),rendered=False))
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('stage',choices=['plan','acquire','validate','run'])
    p.add_argument('--config',default='configs/full-demos.json');a=p.parse_args()
    Path('data/reports').mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[logging.StreamHandler(),logging.FileHandler('data/reports/full-demos.log',encoding='utf-8')])
    config=json.loads(Path(a.config).read_text(encoding='utf-8'))
    if a.stage=='plan':
        estimate=config['max_transfer_bytes']+config['count']*(config['max_zip_bytes']+config['max_demo_bytes'])
        result=dict(config=config,estimated_peak_disk_bytes=estimate,free_bytes=shutil.disk_usage('.').free,
            note='Streaming prefix of part001 only. Source archive is not assumed independent; stop after four complete nested DEM members.')
        atomic_json('data/reports/full-demo-plan.json',result);print(json.dumps(result));return
    rows=acquire(config) if a.stage in ('acquire','run') else read_jsonl(Path(config['output'])/'manifest.jsonl')
    if len(rows)!=config['count']:raise ValueError('Pilot DEM count differs from configured count')
    if a.stage in ('validate','run'):validate(rows,config['parsed_output'],Path(config['output'])/'manifest.jsonl')


if __name__=='__main__':main()
