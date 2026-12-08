"""Explicit image profiles and bounded native-frame batches."""
PROFILES={
 '720p30':dict(width=1280,height=720,output_fps=30,native_fps=32,video_bitrate_kbps=3000),
 '720p60':dict(width=1280,height=720,output_fps=60,native_fps=64,video_bitrate_kbps=4500),
 '1080p30':dict(width=1920,height=1080,output_fps=30,native_fps=32,video_bitrate_kbps=6000),
 '1080p60':dict(width=1920,height=1080,output_fps=60,native_fps=64,video_bitrate_kbps=9000),
}


def frame_batches(chunks,width,height,native_fps,maximum=None):
    if not maximum:return [chunks] if chunks else []
    result=[];batch=[];used=0
    for chunk in chunks:
        # TGA is normally BGR24; allow BGRA32, WAV and headers conservatively.
        size=int((chunk['end_tick']-chunk['start_tick'])/64*native_fps*width*height*4*1.05)
        if size>maximum:raise ValueError('One native clip exceeds the batch budget; shorten max_chunk_seconds')
        if batch and used+size>maximum:result.append(batch);batch=[];used=0
        batch.append(chunk);used+=size
    if batch:result.append(batch)
    return result


def encoded_estimate(seconds,profile,players=10):
    return int(seconds*players*(profile['video_bitrate_kbps']+128)*1000/8*1.03)
