"""Adopt the current render and resume verified chunks after an old-client crash."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import psutil
from render_full_demo_10pov import BASE, ROOT, ENGINE_LOG

driver=ROOT/'scripts/render_full_demo_10pov.py'
receipt=BASE/'render-supervisor.json'
history=[];stalled=0;previous=-1


def restart_at_saved_checkpoint(proc):
    flag=BASE/'restart-after-render.json'
    if not flag.exists():return False
    request=json.loads(flag.read_text())
    if request.get('consumed'):return False
    state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    player=next(p for p in state['players'] if p['number']==request['player'])
    if player['status']=='complete' or not all(c['status']=='encoded' for c in player['chunks']):return False
    request['consumed']=True;request['consumed_at']=time.strftime('%Y-%m-%d %H:%M:%S')
    flag.write_text(json.dumps(request,indent=2)+'\n')
    # All source chunks are already encoded and fully decoded. Stop only this
    # driver's children and client before resuming the final concatenation.
    for child in proc.children(recursive=True):
        if 'ffmpeg' in child.name().lower():child.terminate();child.wait(timeout=10)
    from render_full_demo_10pov import CLIENT
    for game in psutil.process_iter(['exe']):
        if game.info['exe'] and Path(game.info['exe']).resolve()==CLIENT/'game/bin/win64/cs2.exe':
            game.terminate();game.wait(timeout=10)
    proc.terminate();proc.wait(timeout=10)
    return True


def renderers():
    found=[]
    for p in psutil.process_iter(['pid','cmdline','name']):
        try:
            args=p.info['cmdline'] or []
            if p.info['name'].lower() in ('python.exe','pythonw.exe') and any(a.lower()==str(driver).lower() for a in args[1:]):
                found.append(p)
        except (psutil.Error,OSError):pass
    # A Windows venv launcher and its real Python child have the same arguments.
    return [p for p in found if not any(q.ppid()==p.pid for q in found)]


while True:
    state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    done=sum(c['status']=='encoded' for p in state['players'] for c in p['chunks'])
    if state['status']=='complete':
        receipt.write_text(json.dumps({'status':'complete','attempts':history},indent=2)+'\n');break
    active=renderers()
    if len(active)>1:raise RuntimeError('Multiple render drivers; refusing to start another.')
    if active:
        history.append({'adopted_pid':active[0].pid,'encoded_chunks_at_start':done})
        receipt.write_text(json.dumps({'status':'monitoring','attempts':history},indent=2)+'\n')
        try:
            while active[0].is_running() and active[0].status()!=psutil.STATUS_ZOMBIE:
                if restart_at_saved_checkpoint(active[0]):break
                time.sleep(2)
        except psutil.NoSuchProcess:pass
        continue
    if previous>=0:
        stalled=stalled+1 if done==previous else 0
        if stalled>=3 or len(history)>=30:
            receipt.write_text(json.dumps({'status':'needs_investigation','attempts':history},indent=2)+'\n')
            raise RuntimeError('Repeated failure without progress; inspect the latest engine and batch logs.')
    previous=done
    # If the controlling chat/session ended, an old client can outlive its
    # collector. Resume only after closing that exact orphaned archive client.
    from render_full_demo_10pov import CLIENT
    for game in psutil.process_iter(['exe']):
        try:
            if game.info['exe'] and Path(game.info['exe']).resolve()==CLIENT/'game/bin/win64/cs2.exe':
                game.terminate();game.wait(timeout=15)
        except psutil.NoSuchProcess:pass
    stamp=time.strftime('%Y%m%d-%H%M%S')
    if ENGINE_LOG.exists():shutil.copyfile(ENGINE_LOG,BASE/'_work'/f'engine-before-resume-{stamp}.log')
    logfile=BASE/f'batch-auto-resume-{stamp}.log'
    time.sleep(3)
    with logfile.open('w',encoding='utf-8') as log:
        child=subprocess.Popen([sys.executable,'-u',str(driver)],stdout=log,stderr=subprocess.STDOUT,cwd=ROOT)
        history.append({'pid':child.pid,'log':str(logfile),'encoded_chunks_at_start':done})
        receipt.write_text(json.dumps({'status':'running','attempts':history},indent=2)+'\n')
        while child.poll() is None:
            try:
                if restart_at_saved_checkpoint(psutil.Process(child.pid)):break
            except psutil.NoSuchProcess:break
            time.sleep(2)
