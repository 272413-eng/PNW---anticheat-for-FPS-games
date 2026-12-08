"""Extract camera-local motion from a video, with no DEM or initial angle.

Example: python scripts/extract_camera_features.py --input clip.mp4 --output features.csv
The mask assumes 16:9 CS2 first-person footage. FOV must match the recording.
"""
import argparse
from pathlib import Path
import sys

import av
import cv2
import numpy as np
import pandas as pd
from scipy.spatial.transform import Rotation

from optical_flow_study import Raft,mask_and_K,track_lk,raft_points,fit_motion


def extract(input_path,output_path,engine='lk',width=640,hfov=106.2602047,limit=None,geometry='rotation'):
    cv2.setNumThreads(4)
    raft=Raft() if engine=='raft' else None
    mask,K,scale=mask_and_K(width)
    K[0,0]=K[1,1]=width/(2*np.tan(np.deg2rad(hfov)/2))
    rows=[];prev=None;last_vel=None;last_acc=None;last_valid=False;previous_time=None
    last_velocity_time=None;last_acceleration_time=None
    with av.open(str(input_path)) as video:
        for index,frame in enumerate(video.decode(video=0)):
            if limit is not None and index>=limit:break
            assert abs(frame.width/frame.height-16/9)<.01,'The current HUD mask requires 16:9 footage.'
            assert frame.time is not None,'Missing frame presentation timestamp'
            t=float(frame.time)
            image=cv2.resize(frame.to_ndarray(format='bgr24'),(width,width*9//16),interpolation=cv2.INTER_AREA)
            if prev is not None:
                dt=t-previous_time;assert dt>0,'Non-increasing presentation timestamp'
                if raft:
                    flow=raft.batch([(prev,image)])[0];p,q=raft_points(prev,image,flow,mask,scale)
                else:
                    p,q=track_lk(prev,image,mask,scale)
                keep=(q[:,0]>5*scale)&(q[:,0]<width-5*scale)&(q[:,1]>5*scale)&(q[:,1]<width*9/16-5*scale)
                p,q=p[keep],q[keep]
                rr,valid,essential,inliers,residual=fit_motion(p,q,K,scale)
                motion=np.rad2deg(Rotation.from_matrix(rr[0 if geometry=='rotation' else 1]).as_rotvec())[[1,0,2]]
                velocity=motion/dt
                velocity_time=(t+previous_time)/2
                difference=np.mean(abs(cv2.resize(prev,(160,90)).astype(float)-cv2.resize(image,(160,90)).astype(float)))
                # Conservative missing-measurement marker, not a validated scene-cut classifier.
                suspected_cut=bool(not valid and difference>20)
                acceleration_time=(velocity_time+last_velocity_time)/2 if last_velocity_time is not None else None
                acc=(velocity-last_vel)/(velocity_time-last_velocity_time) if valid and last_valid else np.full(3,np.nan)
                jerk=(acc-last_acc)/(acceleration_time-last_acceleration_time) if last_acc is not None and np.isfinite(last_acc).all() and np.isfinite(acc).all() else np.full(3,np.nan)
                row=dict(frame=index,seconds=t,dt_seconds=dt,valid=bool(valid),suspected_cut=suspected_cut,
                         velocity_time_seconds=velocity_time,acceleration_time_seconds=acceleration_time,
                         essential_used=bool(essential and geometry=='essential-hybrid'),tracked_points=len(p),inliers=inliers,residual_pixels=residual,
                         yaw_axis_velocity=velocity[0],pitch_axis_velocity=velocity[1],roll_axis_velocity=velocity[2],
                         angular_speed=float(np.linalg.norm(velocity)),
                         yaw_axis_acceleration=acc[0],pitch_axis_acceleration=acc[1],
                         yaw_axis_jerk=jerk[0],pitch_axis_jerk=jerk[1])
                # Missing estimates remain missing, rather than looking like genuine zero motion.
                if not valid:
                    for k in ['yaw_axis_velocity','pitch_axis_velocity','roll_axis_velocity','angular_speed']:
                        row[k]=np.nan
                rows.append(row)
                last_vel=velocity;last_acc=acc;last_valid=valid
                last_velocity_time=velocity_time;last_acceleration_time=acceleration_time
            prev=image;previous_time=t
    output_path=Path(output_path);output_path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(rows).to_csv(output_path,index=False)
    return dict(pairs=len(rows),valid=sum(r['valid'] for r in rows),output=str(output_path))


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',required=True,type=Path)
    ap.add_argument('--output',required=True,type=Path)
    ap.add_argument('--engine',choices=['lk','raft'],default='lk')
    ap.add_argument('--geometry',choices=['rotation','essential-hybrid'],default='rotation')
    ap.add_argument('--width',type=int,choices=[640,1280],default=640)
    ap.add_argument('--hfov',type=float,default=106.2602047)
    ap.add_argument('--limit-frames',type=int)
    a=ap.parse_args()
    print(extract(a.input,a.output,a.engine,a.width,a.hfov,a.limit_frames,a.geometry))


if __name__=='__main__':main()
