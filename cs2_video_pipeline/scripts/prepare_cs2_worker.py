"""Create an isolated offline client, sharing immutable assets with hard links."""
from pathlib import Path
import os
import shutil
import sys
from render_full_demo_10pov import CLIENT, ROOT, DEMO


def prepare(name):
 target=(ROOT/'data/cs2-workers'/name).resolve()
 if not target.is_relative_to((ROOT/'data/cs2-workers').resolve()):raise ValueError('Worker path outside its workspace')
 count=0
 for folder,dirs,files in os.walk(CLIENT/'game'):
  rel=Path(folder).relative_to(CLIENT)
  dirs[:]=[d for d in dirs if not (d=='movie' and ('csgo' in rel.parts))]
  dest=target/rel;dest.mkdir(parents=True,exist_ok=True)
  for name in files:
   src=Path(folder)/name;dst=dest/name
   if dst.exists() or src.suffix.lower() in ('.log','.mdmp','.tmp','.dem'):continue
   if src.suffix.lower() in ('.vpk','.dll','.exe'):os.link(src,dst)
   else:shutil.copy2(src,dst)
   count+=1
 demo=target/'game/csgo/pnw_worker.dem'
 if not demo.exists():os.link(DEMO,demo)
 print(str(target),count,flush=True)
 return target,demo


if __name__=='__main__':prepare(sys.argv[1])
