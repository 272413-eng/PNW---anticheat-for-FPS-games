"""Audit pinned X-EGO-CS source PTS, action clock and measured-offset declaration."""
import json
from pathlib import Path
import av
import pyarrow.parquet as pq
from PIL import Image,ImageDraw
from pnw.acquire import atomic_json,sha256

root=Path('data/raw/xego_cs')
video=next((root/'video').rglob('*.mp4'))
actions=next((root/'state_action').rglob('*.parquet'))
offsets=next((root/'align').rglob('offsets.json'))
metadata=next((root/'metadata').glob('*.json'))
trajectory=pq.read_table(actions).to_pylist()
off=json.loads(offsets.read_text())['players']['76561198131414911']
points=[0,27,28,29,60,180,239,270]
pts=[];picked=[]
with av.open(str(video)) as c:
    for i,f in enumerate(c.decode(video=0)):
        t=float(f.pts*f.time_base);pts.append(t)
        if i in points:picked.append((i,t,f.to_image()))
sheet=Image.new('RGB',(640,220*4));d=ImageDraw.Draw(sheet)
for j,(i,t,im) in enumerate(picked):
    im.thumbnail((320,180));x=j%2*320;y=j//2*220
    sheet.paste(im,(x,y));d.text((x+3,y+185),f'frame {i}, PTS {t:.6f}s',fill='yellow')
sheet.save('data/reports/xego-contact-sheet.jpg')
atomic_json('data/reports/xego-audit.json',dict(source_sha256=sha256(video),actions_sha256=sha256(actions),
    offset_sha256=sha256(offsets),native_frames=len(pts),native_first_pts=pts[0],native_last_pts=pts[-1],
    actions_rows=len(trajectory),first_tick=trajectory[0]['tick'],last_tick=trajectory[-1]['tick'],
    ticks_continuous=all(b['tick']-a['tick']==1 for a,b in zip(trajectory,trajectory[1:])),
    game_seconds_equal_tick_norm_div_64=all(abs(r['game_sec']-r['tick_norm']/64)<1e-6 for r in trajectory),
    declared_alignment=off,actual_transition_frame_pts=pts[off['transition_frame']],
    semantic_sync_status='imported_unverified',frame_exact_tick_mapping=False,
    note='Source declares measured HUD offset. Structural clock agreement does not independently validate semantic alignment.'))
