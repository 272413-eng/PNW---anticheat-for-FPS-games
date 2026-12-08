"""Find initial loading-logo fades in the first capture of each client session."""
import json
from pathlib import Path
import math
import av
import numpy as np
from PIL import Image,ImageFilter
from render_full_demo_10pov import BASE
from render_context import LOADING_REFERENCE


def vector(gray):
    array=np.asarray(gray)
    crop=array if array.shape==(115,140) else np.asarray(Image.fromarray(array).resize((1280,720),Image.Resampling.BILINEAR))[40:155,1105:1245]
    blur=np.asarray(Image.fromarray(crop).filter(ImageFilter.GaussianBlur(2))).astype(float)
    high=crop.astype(float)-blur
    high=high.ravel();return high/max(1,np.linalg.norm(high))


def main():
    state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'));fps=state['output_fps']
    reference=vector(np.asarray(Image.open(LOADING_REFERENCE).convert('L')))
    rows=[]
    for player in state['players']:
        seen=set()
        for chunk in player['chunks']:
            if chunk['status']!='encoded':continue
            token=chunk['prefix'].split('_')[1]
            if token in seen:continue
            seen.add(token);scores=[];candidate=None;detected=False
            with av.open(chunk['video']) as movie:
                stream=movie.streams.video[0];stream.codec_context.thread_count=4;stream.thread_type='AUTO'
                for i,frame in enumerate(movie.decode(video=0)):
                    if i>=30*fps:break
                    score=float(reference@vector(frame.to_ndarray(format='gray')));scores.append(score)
                    if score>.4:detected=True
                    if not detected and i>=2*fps:break
                    if detected and len(scores)>=10 and max(scores[-10:])<.1:
                        candidate=i-9+math.ceil(fps*.3);break
            if not detected:candidate=0
            if candidate is not None and candidate>=chunk['validation']['decoded_frames']:candidate=None
            row={'player':player['number'],'chunk':chunk['number'],'session':token,'video':chunk['video'],
                 'existing_trim_seconds':chunk.get('trim_leading_seconds',0),'loading_detected':detected,
                 'trim_leading_frames':candidate,'output_fps':fps,'first_score':scores[0],'max_score':max(scores)}
            if candidate is not None and candidate>0:
                preview=BASE/'_work'/f"loading_clean_p{player['number']:02d}_c{chunk['number']:04d}.png"
                with av.open(chunk['video']) as movie:
                    stream=movie.streams.video[0];stream.codec_context.thread_count=4;stream.thread_type='AUTO'
                    movie.seek(int((candidate/fps)/stream.time_base),stream=stream)
                    for frame in movie.decode(video=0):
                        if frame.time is not None and frame.time+.0001>=candidate/fps:
                            frame.to_image().save(preview);break
                row['clean_preview']=str(preview)
            rows.append(row)
            print(player['number'],chunk['number'],'trim',candidate,'frames',flush=True)
    target=BASE/'_work/loading-session-trims.json';temp=target.with_suffix('.json.tmp');temp.write_text(json.dumps({'candidates':rows},indent=2)+'\n');temp.replace(target)


if __name__=='__main__':main()
