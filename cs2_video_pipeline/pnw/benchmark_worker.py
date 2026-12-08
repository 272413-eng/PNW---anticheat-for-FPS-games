"""One isolated, real-data benchmark operation; results never replace pilot manifests."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import time


def main():
    p=argparse.ArgumentParser();p.add_argument('--spec',required=True);a=p.parse_args()
    spec=json.loads(Path(a.spec).read_text(encoding='utf-8'))
    root=Path(spec['output']);root.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter();phases={}
    def measured(name,fn):
        t=time.perf_counter();value=fn();phases[name]=time.perf_counter()-t;return value
    if spec['stage']=='demo_pipeline':
        from .acquire import sha256
        from .demo_framing import inspect_demo
        from demoparser2 import DemoParser
        row=spec['row'];path=Path(row['demo_path'])
        hashes=measured('checksums',lambda:[sha256(path),sha256(row['zip_path'])])
        assert hashes==[row['demo_sha256'],row['zip_sha256']]
        framing=measured('framing',lambda:inspect_demo(path))
        parser=DemoParser(str(path))
        header=measured('parse_header',parser.parse_header)
        events=measured('parse_events',lambda:parser.parse_events(['round_start','round_end','player_death','weapon_fire','player_hurt']))
        counts={};outputs=[]
        def export():
            for name,df in sorted(events,key=lambda v:v[0]):
                dest=root/(name+'.parquet');df.reindex(sorted(df.columns),axis=1).to_parquet(dest,index=False)
                outputs.append(dict(path=str(dest),bytes=dest.stat().st_size,sha256=sha256(dest)));counts[name]=len(df)
        measured('export_parquet',export)
        result=dict(input_bytes=path.stat().st_size,media_seconds=framing['file_info']['playback_seconds'],
            input_sha256=hashes[0],event_counts=counts,outputs=outputs,output_bytes=sum(x['bytes'] for x in outputs),
            recording_complete=framing['recording_complete'])
    elif spec['stage']=='cached_extract':
        from .full_demos import acquire
        c=spec['config'];c['output']=str(root/'extracted');c['max_transfer_bytes']=0
        rows=acquire(c)
        r=json.loads((root/'extracted/range-report.json').read_text())
        assert r['transferred_bytes']==0
        result=dict(input_bytes=r['source_prefix_end'],media_seconds=spec['media_seconds'],network_bytes=0,
            output_bytes=sum(r['demo_bytes']+r['zip_bytes'] for r in rows),demos=len(rows))
    elif spec['stage']=='transcode':
        from .video import probe
        from .acquire import sha256
        import imageio_ffmpeg
        source=spec['input'];info=probe(source);out=root/'video.mp4'
        cmd=[imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-y',
            '-threads','4','-i',source,'-map','0:v:0','-an',
            '-vf','fps=16,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1',
            '-c:v','libx264','-preset','medium','-crf','18','-threads',str(spec['encoder_threads']),
            '-pix_fmt','yuv420p','-movflags','+faststart',str(out)]
        measured('ffmpeg',lambda:subprocess.run(cmd,check=True))
        final=probe(out)
        result=dict(input_bytes=Path(source).stat().st_size,media_seconds=info['duration'],input_sha256=sha256(source),
            source_info=info,output_info=final,output_bytes=out.stat().st_size,output_path=str(out),
            output_sha256=sha256(out),command=cmd,gpu_encoding=False)
    elif spec['stage']=='video_qc':
        from .video import validate_video,probe
        source=spec['input'];info=probe(source)
        qc=validate_video(source,dict(width=1280,height=720,fps=16),info['duration'])
        assert qc['ok'],qc
        result=dict(input_bytes=Path(source).stat().st_size,media_seconds=info['duration'],output_bytes=0,qc=qc)
    else:raise ValueError('Unknown benchmark stage')
    result.update(stage=spec['stage'],operation_wall_seconds=time.perf_counter()-start,phase_wall_seconds=phases,
        measured_output_folder=str(root))
    (root/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')


if __name__=='__main__':main()
