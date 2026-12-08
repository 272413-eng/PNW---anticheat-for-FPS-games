"""Dedicated WSLg/Wine container; does not touch the Windows render queue."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
WORK=ROOT/'data/wslg-render'
NAME='pnw-wslg-render'
IMAGE='pnw-headless-lab:local'
DISTRO='PNW-Render'


def run(args,log=None,timeout=120):
    result=subprocess.run(args,capture_output=True,encoding='utf-8',errors='replace',timeout=timeout)
    output=result.stdout+result.stderr
    if log:(WORK/log).write_text(output,encoding='utf-8')
    print(output[-4500:])
    return result


def base_args():
    wsl='\\\\wsl.localhost\\'+DISTRO
    # The image's inherited health check expects Selkies, which WSLg replaces.
    args=['--no-healthcheck','--gpus','all','--device=/dev/dxg','--cpus','8','--memory','10g','--shm-size','2g','--user','1000:1000']
    for source,target,readonly in [(wsl+'\\mnt\\wslg','/mnt/wslg',True),
        (wsl+'\\usr\\lib\\wsl','/usr/lib/wsl',True),(wsl+'\\opt\\pnw-render','/state',False),
        (str(WORK),'/workspace',False),(str(ROOT/'docker/headless/preflight.py'),'/opt/pnw/preflight.py',True),
        (str(ROOT/'pnw'),'/opt/pnw/pnw',True)]:
        args+=['--mount','type=bind,src='+source+',target='+target+(',readonly' if readonly else '')]
    env=dict(DISPLAY=':0',XDG_RUNTIME_DIR='/mnt/wslg/runtime-dir',PULSE_SERVER='unix:/mnt/wslg/PulseServer',
        LD_LIBRARY_PATH='/usr/lib/wsl/lib',GALLIUM_DRIVER='d3d12',MESA_D3D12_DEFAULT_ADAPTER_NAME='NVIDIA',
        HOME='/state/home',WINEPREFIX='/state/prefix',WINEARCH='win64',WINEDEBUG='-all',PYTHONPATH='/opt/pnw',
        WINEDLLOVERRIDES='dxgi,d3d11=b;mscoree,mshtml=',NVIDIA_DRIVER_CAPABILITIES='compute,utility,video')
    for key,value in env.items():args+=['--env',key+'='+value]
    return args


def entry():
    path=WORK/'container-entry.sh'
    path.write_text('#!/bin/bash\nset -eu\nif [ ! -e /tmp/.X11-unix ]; then ln -s /mnt/wslg/.X11-unix /tmp/.X11-unix; fi\nexec "$@"\n',encoding='utf-8',newline='\n')
    return ['--entrypoint','bash',IMAGE,'/workspace/container-entry.sh']


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('action',choices=['probe','start','prepare-client','game','steam','status','stop'])
    ap.add_argument('--backend',choices=['wined3d','dxvk','vulkan'],default='wined3d')
    args=ap.parse_args();WORK.mkdir(parents=True,exist_ok=True)
    vk_env=['--env','VK_DRIVER_FILES=/workspace/dzn_icd.json','--env','LD_LIBRARY_PATH=/state/mesa-install/lib:/usr/lib/wsl/lib'] if args.backend!='wined3d' else []
    if args.action=='probe':
        result=run(['docker','run','--rm',*base_args(),*vk_env,*entry(),'python3','/opt/pnw/preflight.py','--mode','graphics' if vk_env else 'wslg','--output','/workspace/preflight-'+args.backend+'.json'],'preflight-'+args.backend+'.log')
    elif args.action=='start':
        source=json.loads((ROOT/'data/grant-comparison/source-selection.json').read_text(encoding='utf-8'))['positive_source']['source_path']
        mounts=[]
        for src,dst,ro in [(ROOT/'data/cs2-workers/wslg-proof','/cs2',True),(ROOT/'vendor/hlae-2.153.1','/hlae',True),(Path(source),'/input/source.dem',True)]:
            mounts+=['--mount','type=bind,src='+str(src)+',target='+dst+(',readonly' if ro else '')]
        result=run(['docker','run','-d','--init','--name',NAME,'--label','pnw.purpose=wslg-render-test',*base_args(),*mounts,*entry(),'sleep','infinity'],'start.log')
    elif args.action=='prepare-client':
        active=subprocess.run(['docker','exec',NAME,'pgrep','-f','^/state/cs2/game/bin/win64/cs2.exe'],capture_output=True)
        if active.returncode==0:raise RuntimeError('Stop this container game before copying its client')
        result=run(['docker','exec',NAME,'mkdir','-p','/state/cs2'])
        if result.returncode:raise SystemExit(result.returncode)
        result=run(['docker','exec',NAME,'cp','-a','/cs2/game','/state/cs2/'],'copy-game-to-linux.log',1800)
    elif args.action=='game':
        ready=subprocess.run(['docker','exec',NAME,'test','-f','/state/prefix/system.reg'],capture_output=True)
        if ready.returncode:
            boot=run(['docker','exec',NAME,'timeout','120s','wineboot','--init'],'wineboot.log',140)
            if boot.returncode:raise SystemExit(boot.returncode)
        runtime=['-e','SteamAppId=730','-e','SteamGameId=730','-e','SteamNoOverlayUI=1']
        overrides='dxgi,d3d11='+('n' if args.backend=='dxvk' else 'b')+';vulkan-1,winevulkan=b;mscoree,mshtml=;gameoverlayrenderer,gameoverlayrenderer64='
        runtime+=['-e','WINEDLLOVERRIDES='+overrides]
        if args.backend!='wined3d':runtime+=['-e','VK_DRIVER_FILES=/workspace/dzn_icd.json','-e','LD_LIBRARY_PATH=/state/mesa-install/lib:/usr/lib/wsl/lib','-e','DXVK_LOG_PATH=/workspace']
        result=run(['docker','exec','-w','/state/cs2/game/bin/win64',*runtime,NAME,'timeout','-k','5s','180s','wine','/state/cs2/game/bin/win64/cs2.exe',
            '-steam','-insecure','-windowed','-w','1280','-h','720','-novid','-nojoy','-condebug','-conclearlog',
            *(['-vulkan'] if args.backend=='vulkan' else []),
            '+fps_max','30','+playdemo','Z:/input/source.dem'],'game-'+args.backend+'.log',200)
    elif args.action=='steam':
        result=run(['docker','exec','-d',NAME,'wine','C:\\Program Files (x86)\\Steam\\Steam.exe'])
    elif args.action=='status':
        result=run(['docker','ps','-a','--filter','name=^/'+NAME+'$','--format','{{.Names}} {{.Status}}'])
    else:
        result=run(['docker','stop',NAME])
    raise SystemExit(result.returncode)


if __name__=='__main__':main()
