"""Real-media local MKV import check, isolated from the delivered manifest."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import imageio_ffmpeg
from pnw.video import normalize
from pnw.acquire import atomic_json

root=Path.cwd()
config=json.loads((root/'configs/pilot.json').read_text(encoding='utf-8'))
source=(root/config['clips'][0]['path']).resolve()
with tempfile.TemporaryDirectory() as td:
    mkv=Path(td)/'local.mkv'
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-y',
                    '-i',str(source),'-t','2','-c','copy',str(mkv)],check=True)
    clip=dict(path=str(mkv),source='local_import_check',source_record_id='remux_of_hf_pilot',
        start_seconds=0,end_seconds=2,game='CS2')
    try:
        os.chdir(td)
        rows=normalize(dict(profile=config['profile'],clips=[clip]))
        assert len(rows)==1 and rows[0]['duration_seconds']==2 and rows[0]['label']=='unlabeled'
    finally:
        os.chdir(root)
atomic_json(root/'data/reports/local-import-check.json',dict(ok=True,format='mkv',duration_seconds=2,
    source=str(source),independent_source=False,temporary_outputs_removed=True))
