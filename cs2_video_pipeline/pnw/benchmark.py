"""Reproducible process-tree benchmark on complete pilot DEMs and complete available videos."""
import argparse
import csv
from datetime import datetime,timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import psutil
from .acquire import atomic_json,sha256
from .core import read_jsonl,write_jsonl


def measure(spec,out,sample_interval=.01,timeout=600):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    spec=dict(spec,output=str(out.resolve()));atomic_json(out/'spec.json',spec)
    samples=[];peaks=dict(rss=0,private=0,threads=0);last_cpu={};last_io={}
    started=time.perf_counter()
    with (out/'process.log').open('w',encoding='utf-8') as log:
        proc=subprocess.Popen([sys.executable,'-m','pnw.benchmark_worker','--spec',str((out/'spec.json').resolve())],stdout=log,stderr=log)
        parent=psutil.Process(proc.pid)
        while proc.poll() is None:
            elapsed=time.perf_counter()-started
            if elapsed>timeout:
                for child in parent.children(recursive=True):child.kill()
                proc.kill();proc.wait();raise TimeoutError('Benchmark worker timeout')
            rss=private=threads=0
            try:members=[parent]+parent.children(recursive=True)
            except psutil.Error:members=[]
            for member in members:
                try:
                    m=member.memory_info();c=member.cpu_times();io=member.io_counters()
                    rss+=m.rss;private+=getattr(m,'private',m.vms);threads+=member.num_threads()
                    last_cpu[member.pid]=c.user+c.system
                    last_io[member.pid]=dict(read_bytes=io.read_bytes,write_bytes=io.write_bytes)
                except psutil.Error:pass
            peaks['rss']=max(peaks['rss'],rss);peaks['private']=max(peaks['private'],private);peaks['threads']=max(peaks['threads'],threads)
            samples.append(dict(elapsed_seconds=elapsed,rss_bytes=rss,private_bytes=private,threads=threads))
            time.sleep(sample_interval)
    wall=time.perf_counter()-started
    write_jsonl(out/'samples.jsonl',samples)
    if proc.returncode!=0:raise RuntimeError(f'Benchmark failed: see {out}/process.log')
    result=json.loads((out/'result.json').read_text(encoding='utf-8'))
    result.update(case=spec['case'],repeat=spec['repeat'],wall_seconds=wall,
        peak_tree_rss_bytes=peaks['rss'],peak_tree_private_bytes=peaks['private'],peak_tree_threads=peaks['threads'],
        sampled_tree_cpu_seconds=sum(last_cpu.values()),
        sampled_process_io_read_bytes=sum(x['read_bytes'] for x in last_io.values()),
        sampled_process_io_write_bytes=sum(x['write_bytes'] for x in last_io.values()),
        sample_interval_seconds=sample_interval,sample_count=len(samples),returncode=proc.returncode,
        real_time_factor=wall/result['media_seconds'],media_hours_per_wall_hour=result['media_seconds']/wall)
    atomic_json(out/'measurement.json',result)
    return result


def summarize(records):
    groups={}
    for row in records:groups.setdefault((row['stage'],row['case']),[]).append(row)
    result=[]
    for (stage,case),rows in groups.items():
        walls=[r['wall_seconds'] for r in rows];seconds=rows[0]['media_seconds']
        result.append(dict(stage=stage,case=case,repeats=len(rows),media_seconds=seconds,
            median_wall_seconds=statistics.median(walls),min_wall_seconds=min(walls),max_wall_seconds=max(walls),
            max_peak_rss_mib=max(r['peak_tree_rss_bytes'] for r in rows)/2**20,
            max_peak_private_mib=max(r['peak_tree_private_bytes'] for r in rows)/2**20,
            median_cpu_seconds=statistics.median(r['sampled_tree_cpu_seconds'] for r in rows),
            wall_seconds_per_media_hour=statistics.median(walls)*3600/seconds,
            median_output_bytes=statistics.median(r['output_bytes'] for r in rows),
            output_gb_per_media_hour=statistics.median(r['output_bytes'] for r in rows)/1e9*3600/seconds))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--output',default='data/benchmarks/grant-pilot');p.add_argument('--skip-extraction',action='store_true')
    a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise SystemExit('Benchmark output must be empty: choose a fresh --output folder to preserve measurements and avoid accidental cache-hit timings.')
    if a.repeats<1:raise ValueError('Positive repeat count required')
    hardware=json.loads(Path('data/reports/benchmark-hardware.json').read_text(encoding='utf-8-sig')) if Path('data/reports/benchmark-hardware.json').exists() else {}
    metadata=dict(started_at=datetime.now(timezone.utc).isoformat(),platform=platform.platform(),python=sys.version,
        logical_cpus=psutil.cpu_count(),physical_cpus=psutil.cpu_count(logical=False),ram_bytes=psutil.virtual_memory().total,
        hardware=hardware,repeats=a.repeats,parallel_workers=1,sample_interval_seconds=.01,
        cache_policy='fresh interpreter and outputs each repeat; OS filesystem cache not flushed; extraction source ranges already cached',
        versions={k:importlib.metadata.version(k) for k in ['psutil','av','imageio-ffmpeg','demoparser2','pyarrow','zstandard']},
        limitations=['RSS is sampled sum for worker+descendants, shared pages may be counted more than once',
            'Private bytes measure commit, not total machine RAM requirements',
            'CPU/IO are last observed process counters and may undercount short-lived children',
            'No measured DEM-to-video game render; no measured cold network acquisition or GPU render memory'])
    atomic_json(out/'environment.json',metadata)
    rows=read_jsonl('data/full_demo_pilot/manifest.jsonl')
    for row in rows:
        for key in ['demo_path','zip_path']:row[key]=str(Path(row[key]).resolve())
    videos=[('hf_full_62s',next(Path('data/raw/hf_cs2').rglob('video.mp4'))),
            ('xego_full_9s',next(Path('data/raw/xego_cs/video').rglob('*.mp4')))]
    records=[]
    if not a.skip_extraction:
        c=json.loads(Path('configs/full-demos.json').read_text())
        # Prime only the 32-byte header range if absent; benchmark itself enforces zero network bytes.
        from .remotezip import RangeReader
        rr=RangeReader(c['url'],c['part_size'],32)
        rr.read(32)
        atomic_json(out/'extraction-setup.json',dict(header_setup_network_bytes=rr.transferred,excluded_from_benchmark=True))
        for repeat in range(1,a.repeats+1):
            spec=dict(stage='cached_extract',case='four_full_demos',repeat=repeat,config=c,media_seconds=sum(r['playback_seconds'] for r in rows))
            result=measure(spec,out/f'extract-{repeat}');records.append(result)
            print(f'extract {repeat}: {result["wall_seconds"]:.3f}s, RAM {result["peak_tree_rss_bytes"]/2**20:.1f} MiB',flush=True)
    for row in rows:
        case=Path(row['demo_path']).stem
        for repeat in range(1,a.repeats+1):
            spec=dict(stage='demo_pipeline',case=case,repeat=repeat,row=row)
            result=measure(spec,out/f'{case}-{repeat}');records.append(result)
            print(f'demo {case} {repeat}: {result["wall_seconds"]:.3f}s, RAM {result["peak_tree_rss_bytes"]/2**20:.1f} MiB',flush=True)
    for case,path in videos:
        for repeat in range(1,a.repeats+1):
            result=measure(dict(stage='transcode',case=case,repeat=repeat,input=str(path.resolve()),encoder_threads=8),out/f'{case}-encode-{repeat}')
            records.append(result)
            print(f'encode {case} {repeat}: {result["wall_seconds"]:.3f}s, RAM {result["peak_tree_rss_bytes"]/2**20:.1f} MiB',flush=True)
            result=measure(dict(stage='video_qc',case=case,repeat=repeat,input=result['output_path']),out/f'{case}-qc-{repeat}')
            records.append(result)
    write_jsonl(out/'measurements.jsonl',records)
    summary=summarize(records);atomic_json(out/'summary.json',summary)
    with (out/'summary.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(summary[0]));writer.writeheader();writer.writerows(summary)
    print('Benchmark complete:',out,flush=True)


if __name__=='__main__':main()
