"""Fully decode a completed MP4 on NVDEC and verify its format and frame count."""
import json
from pathlib import Path
import re
import subprocess
import time
import av
import imageio_ffmpeg


def validate_video_gpu(path,expected,fps=60,width=1280,height=720):
 path=Path(path);begin=time.monotonic()
 with av.open(str(path)) as video:
  stream=video.streams.video[0]
  if (stream.width,stream.height)!=(width,height) or stream.average_rate!=fps:
   raise RuntimeError(f'Wrong video format: {path}')
 command=[imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-nostdin','-xerror','-err_detect','explode',
          '-hwaccel','cuda','-hwaccel_output_format','cuda','-i',str(path),'-an',
          '-fps_mode','passthrough','-f','null','-','-progress','pipe:1','-nostats']
 result=subprocess.run(command,capture_output=True,encoding='utf-8',errors='replace')
 log=path.with_suffix('.gpu-decode.log');log.write_text(result.stderr+'\n'+result.stdout,encoding='utf-8')
 counts=re.findall(r'^frame=(\d+)',result.stdout,re.M)
 count=int(counts[-1]) if counts else -1
 if result.returncode or count!=expected:
  raise RuntimeError(f'Full GPU decode failed or frame count {count} != {expected}: {log}')
 return {'decoded_frames':count,'seconds':count/fps,'bytes':path.stat().st_size,'full_decode_ok':True,
         'decoder':'NVIDIA NVDEC','decode_seconds':time.monotonic()-begin,
         'motion_checked_in_source_chunks':True,'decode_log':str(log)}
