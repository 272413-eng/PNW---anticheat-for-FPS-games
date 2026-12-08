"""Finish saved-clip loading cleanup and validation after autonomous collection."""
import json
from pathlib import Path
import subprocess
import sys
import time
import hashlib
import psutil
from render_full_demo_10pov import BASE,ROOT,DEMO

receipt=BASE/'background-finish.json'


def save(status,**extra):
    receipt.write_text(json.dumps({'status':status,'updated_at':time.strftime('%Y-%m-%d %H:%M:%S'),**extra},indent=2)+'\n')


def run(script,*args):
    with (BASE/(script+'.background.log')).open('a',encoding='utf-8') as log:
        subprocess.run([sys.executable,'-u',str(ROOT/'scripts'/script),*args],stdout=log,stderr=subprocess.STDOUT,check=True,cwd=ROOT)


try:
    save('waiting_for_collection')
    while True:
        state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
        if state['status']=='complete':break
        sup=BASE/'render-supervisor.json'
        if sup.exists() and json.loads(sup.read_text()).get('status')=='needs_investigation':
            raise RuntimeError('The collection supervisor stopped after repeated failure without progress.')
        time.sleep(10)
    # Give the driver and watcher time to close their files.
    time.sleep(5)
    for proc in psutil.process_iter(['name','cmdline']):
        try:
            args=proc.info['cmdline'] or []
            if (proc.info['name'] or '').lower()=='python.exe' and any(a.lower()==str(ROOT/'scripts/audit_rendered_pov.py').lower() for a in args):proc.terminate()
        except psutil.NoSuchProcess:pass
    save('cleaning_loading_intros')
    for attempt in range(8):
        run('scan_loading_intros.py')
        plan=json.loads((BASE/'_work/loading-session-trims.json').read_text())['candidates']
        unresolved=[r for r in plan if r['loading_detected'] and r['trim_leading_frames'] is None]
        if not unresolved:break
        # A very short first life can contain only the loading screen. Preserve
        # it as excluded source and inspect the next capture in that session.
        state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
        for row in unresolved:
            p=next(p for p in state['players'] if p['number']==row['player'])
            c=next(c for c in p['chunks'] if c['number']==row['chunk'])
            if c['validation']['seconds']>30 or len(p['chunks'])<2:
                raise RuntimeError('An unusually long loading interval requires review; original MP4s are preserved.')
            c['exclusion_reason']='Loading screen did not clear within this short capture.'
            p.setdefault('excluded_loading_chunks',[]).append(c);p['chunks'].remove(c);p['status']='needs_rebuild'
            audit=BASE/'pov-audit.json'
            if audit.exists():
                a=json.loads(audit.read_text());a['chunks'].pop(f"p{p['number']:02d}_{c['number']:04d}",None);audit.write_text(json.dumps(a,indent=2)+'\n')
        state['status']='postprocessing_loading_cuts'
        temp=BASE/'manifest.json.tmp';temp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temp.replace(BASE/'manifest.json')
    else:raise RuntimeError('Repeated loading-only clips require review.')
    run('apply_loading_trims.py')
    save('rebuilding_clean_mp4s')
    run('render_full_demo_10pov.py')
    save('checking_pov_samples')
    run('audit_rendered_pov.py')
    run('report_collection_times.py')
    state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    if len(state['players'])!=10 or any(p['status']!='complete' or not p['validation']['full_decode_ok'] for p in state['players']):
        raise RuntimeError('Final ten-player validation is incomplete.')
    with DEMO.open('rb') as stream:source_hash=hashlib.file_digest(stream,'sha256').hexdigest()
    if source_hash!=state['source_demo_sha256']:raise RuntimeError('Source DEM hash changed.')
    save('complete',output_fps=state['output_fps'],files=[p['output'] for p in state['players']],source_demo_sha256=source_hash)
    (BASE/'GOTOWE.txt').write_text('Gotowe: 10 filmów MP4, 30 FPS.\nCzasy zbierania: collection-times.md\nSzczegóły kontroli: manifest.json, pov-audit.json, background-finish.json\n',encoding='utf-8')
except BaseException as error:
    save('needs_review',error=str(error))
    raise
