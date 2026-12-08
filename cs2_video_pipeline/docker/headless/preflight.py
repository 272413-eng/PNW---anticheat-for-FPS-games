"""Hardware/display diagnostic only. Never starts Steam, CS2, Wine or a renderer."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def command(args,timeout=60):
    start=time.monotonic()
    try:
        result=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
        return dict(command=args,code=result.returncode,stdout=result.stdout[-20000:],stderr=result.stderr[-10000:],seconds=time.monotonic()-start)
    except (OSError,subprocess.TimeoutExpired) as error:
        return dict(command=args,code=-1,stdout='',stderr=str(error),seconds=time.monotonic()-start)


def hardware_vulkan(text):
    # Only device blocks count. An installed NVIDIA instance layer does not
    # prove that a physical NVIDIA Vulkan device was exposed to the container.
    blocks=re.split(r'(?m)^\s*GPU\d+:\s*$',text)[1:]
    return any(('nvidia' in block.lower() or re.search(r'vendorID\s*=\s*0x10de',block,re.I))
        and not any(s in block.lower() for s in ('llvmpipe','lavapipe','swiftshader','softpipe')) for block in blocks)


def hardware_glx(text):
    renderer=re.search(r'OpenGL renderer string:\s*(.+)',text,re.I)
    return bool(renderer and not any(s in renderer[1].lower() for s in ('llvmpipe','lavapipe','swiftshader','softpipe','software rasterizer'))
        and any(s in renderer[1].lower() for s in ('nvidia','geforce','quadro','rtx','tesla','grid')))


def diagnose(mode='gpu',runner=command,demo=None):
    report=dict(schema_version=1,created_at=datetime.now(timezone.utc).isoformat(),mode=mode,
        display=os.environ.get('DISPLAY'),checks={},blockers=[],warnings=[],cs2_render_verified=False,
        scope='GPU/video/display preflight. Success is not proof that CS2, historical demos, HLAE or camera control work.')
    checks=report['checks']
    checks['nvidia']=runner(['nvidia-smi','--query-gpu=name,driver_version,memory.total','--format=csv,noheader'])
    if checks['nvidia']['code'] or not checks['nvidia']['stdout'].strip():report['blockers'].append('nvidia_unavailable')
    checks['vulkan']=runner(['vulkaninfo','--summary'])
    if checks['vulkan']['code'] or not hardware_vulkan(checks['vulkan']['stdout']):
        report['warnings' if mode=='wslg' else 'blockers'].append('hardware_vulkan_not_detected')
    # A tiny synthetic clip checks real encoder/decoder initialization, not just
    # whether ffmpeg was compiled with those codec names. Temporary bytes only.
    with tempfile.TemporaryDirectory(prefix='pnw-gpu-probe-') as td:
        output=Path(td)/'synthetic.mp4'
        checks['nvenc']=runner(['ffmpeg','-hide_banner','-nostdin','-y','-loglevel','error',
            '-f','lavfi','-i','color=c=black:s=1280x720:r=30','-frames:v','12',
            '-c:v','h264_nvenc','-pix_fmt','yuv420p',str(output)])
        if checks['nvenc']['code']:report['blockers'].append('nvenc_failed')
        else:
            checks['nvdec']=runner(['ffmpeg','-hide_banner','-nostdin','-xerror','-loglevel','error',
                '-c:v','h264_cuvid','-i',str(output),'-an','-f','null','-'])
            if checks['nvdec']['code'] or any(t in checks['nvdec']['stderr'].lower() for t in ('hwaccel initialisation','cuvidcreatedecoder','failed setup')):
                report['blockers'].append('nvdec_failed')
    if mode in ('graphics','wslg'):
        checks['glx']=runner(['glxinfo','-B'])
        if checks['glx']['code'] or not hardware_glx(checks['glx']['stdout']):report['blockers'].append('hardware_display_context_unavailable')
    if demo:
        try:
            from pnw.demo_header import read_header
            with Path(demo).open('rb') as src:header,_=read_header(src)
            report['demo_header']={k:header.get(k) for k in ('game','patch_version','map_name','header_status')}
            if header.get('game')!='CS2':report['blockers'].append('not_a_cs2_demo')
        except (OSError,ValueError) as error:report['blockers'].append('demo_header_unreadable');report['demo_error']=str(error)
    report['status']='infrastructure_ready' if not report['blockers'] else 'needs_setup'
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['gpu','graphics','wslg'],default='gpu')
    parser.add_argument('--output',default='/tmp/pnw-preflight.json');parser.add_argument('--demo')
    args=parser.parse_args();report=diagnose(args.mode,demo=args.demo)
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    temporary=output.with_suffix('.tmp');temporary.write_text(json.dumps(report,indent=2),encoding='utf-8');temporary.replace(output)
    print(json.dumps(report,indent=2))
    if report['blockers']:raise SystemExit(2)


if __name__=='__main__':main()
