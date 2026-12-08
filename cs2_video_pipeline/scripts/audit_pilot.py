"""Reproduce structural audit and contact sheet; visual findings are explicitly manual."""
import json
from pathlib import Path
import av
import pyarrow.parquet as pq
from PIL import Image, ImageDraw
from pnw.acquire import atomic_json, sha256
from pnw.core import read_jsonl

root = Path('data/raw/hf_cs2/complete/3691231504_1000003064')
state = pq.read_table(root/'round_01/76561198244780440/state.parquet')
tt = state['tick'].to_pylist()
meta = json.loads((root/'metadata.json').read_text(encoding='utf-8'))
video = root/'round_01/76561198244780440/video.mp4'
with av.open(str(video)) as c:
    frames = c.streams.video[0].frames
report = dict(state_rows=len(tt), first_tick=min(tt), last_tick=max(tt),
    continuous_ticks=all(b-a==1 for a,b in zip(tt,tt[1:])), native_frames=frames,
    rows_equal_four_times_frames=len(tt)==4*frames, metadata_round_1=meta['rounds'][0],
    visual_check=dict(method='manual inspection of decoded frame at source second 58',
        observed_feed=['LOVESTGJW... -> Ax1G0D','Jammmmm -> Neymar Junior'],
        corresponding_table_ticks=[6120,6156],
        declared_origin=56, declared_tick_at_58=56+58*64,
        conclusion='contradiction; reject mapping, do not infer replacement origin'),
    verdict='sync_rejected', source_video_sha256=sha256(video))
atomic_json('data/reports/alignment-audit.json', report)
rows=read_jsonl('data/processed/manifest.jsonl')
sheet=Image.new('RGB',(960,180*len(rows)))
d=ImageDraw.Draw(sheet)
for i,r in enumerate(rows):
    with av.open(r['video_path']) as c:
        frames=list(c.decode(video=0))
    for j,k in enumerate([0,64,127]):
        im=frames[k].to_image();im.thumbnail((320,180));sheet.paste(im,(320*j,180*i))
        d.text((320*j+3,180*i+3),f"source {r['start_seconds']+k/16:.3f}s",fill='yellow')
    if r['start_seconds']==54:
        frames[64].to_image().save('data/reports/frame-58.png')
sheet.save('data/reports/contact-sheet.jpg')
