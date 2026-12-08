"""Sample rendered player-name HUDs against the inspected reference for each POV.

This supplements native tick/slot mapping and full decoding; it is an image
consistency check, not OCR or an independent proof of Steam identity.
"""
import argparse
import json
from pathlib import Path
import time
import av
import numpy as np
from PIL import Image
from render_full_demo_10pov import BASE


def fingerprint(image):
    a=np.asarray(image.resize((1280,720),Image.Resampling.BILINEAR))[680:692,490:618,:].max(2).astype(float)
    a=np.maximum(0,a-np.percentile(a,35,axis=1)[:,None]-10)
    return a.ravel()/max(1,np.linalg.norm(a))


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--watch',action='store_true');args=ap.parse_args()
    report=BASE/'pov-audit.json'
    audit=json.loads(report.read_text()) if report.exists() else {'method':'sampled HUD name image consistency, not OCR','chunks':{}}
    while True:
        state=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
        fps=state['output_fps']
        for player in state['players']:
            if player['chunks'][0]['status']!='encoded':continue
            preview=BASE/'_work'/f"p{player['number']:02d}_0000.png"
            if not preview.exists():continue
            ref=fingerprint(Image.open(preview))
            for chunk in player['chunks']:
                key=f"p{player['number']:02d}_{chunk['number']:04d}"
                if chunk['status']!='encoded' or key in audit['chunks']:continue
                n=chunk['validation']['decoded_frames'];samples=sorted({0,n//2,n-1,*range(fps*10,n,fps*10)})
                scores=[]
                with av.open(chunk['video']) as video:
                    stream=video.streams.video[0]
                    stream.codec_context.thread_count=4
                    stream.thread_type='AUTO'
                    for index in samples:
                        wanted=index/fps
                        video.seek(int(wanted/stream.time_base),stream=stream)
                        for frame in video.decode(video=0):
                            if frame.time is not None and frame.time+0.0001>=wanted:
                                score=float(ref@fingerprint(frame.to_image()))
                                scores.append({'frame':index,'similarity':round(score,4)})
                                if score<0.72:
                                    frame.to_image().save(BASE/'_work'/f'{key}_review_{index}.png')
                                break
                        else:raise RuntimeError(f'Cannot sample {key} frame {index}')
                audit['chunks'][key]={'player':player['number'],'minimum_similarity':min(s['similarity'] for s in scores),
                                      'samples':scores,'needs_review':any(s['similarity']<.72 for s in scores)}
                tmp=report.with_suffix('.json.tmp');tmp.write_text(json.dumps(audit,indent=2)+'\n');tmp.replace(report)
        if not args.watch or state['status'] in ('complete','partial'):break
        time.sleep(2)
    print('Audited',len(audit['chunks']),'chunks; review',sum(x['needs_review'] for x in audit['chunks'].values()),flush=True)


if __name__=='__main__':main()
