import json
import hashlib
import subprocess
from pathlib import Path
import av
import imageio_ffmpeg
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from . import __version__
from .acquire import sha256, atomic_json
from .core import normalize_label, ticks, assign_groups, write_jsonl, validate_annotation_target


def probe(path):
    with av.open(str(path)) as c:
        s = c.streams.video[0]
        duration = float(s.duration * s.time_base) if s.duration is not None else (c.duration / av.time_base if c.duration is not None else None)
        if duration is None or s.average_rate is None:
            raise ValueError('Source has no usable duration/FPS; inspect timestamps before import')
        return dict(codec=s.codec_context.name, pixel_format=s.codec_context.format.name,
                    width=s.width, height=s.height, fps=float(s.average_rate),
                    frames=s.frames, duration=duration)


def validate_video(path, profile, duration):
    info = probe(path)
    errors = []
    for key, value in dict(codec='h264', pixel_format='yuv420p', width=profile['width'],
                           height=profile['height'], fps=profile['fps']).items():
        if info[key] != value:
            errors.append(f'{key}: {info[key]} != {value}')
    black = frozen = longest = run = count = 0
    previous = None
    timestamps = []
    # Full decode, not just container inspection. Low-res luminance for quality heuristics.
    with av.open(str(path)) as c:
        for frame in c.decode(video=0):
            x = frame.reformat(width=160, height=90, format='gray').to_ndarray()
            black += int(float(x.mean()) < 5 and float(x.std()) < 3)
            same = previous is not None and float(np.abs(x.astype(float)-previous).mean()) < 0.15
            run = run + 1 if same else 0
            frozen += int(same)
            longest = max(longest, run)
            previous = x.astype(float)
            timestamps.append(float(frame.pts * frame.time_base))
            count += 1
    if count != round(duration * profile['fps']):
        errors.append('decoded frame count differs from requested duration')
    if abs(info['duration'] - duration) > 1 / profile['fps']:
        errors.append('duration mismatch')
    if len(timestamps) > 1 and not np.allclose(np.diff(timestamps), 1/profile['fps'], atol=1e-5):
        errors.append('nonuniform timestamps')
    if black > max(1, count * .1):
        errors.append('too many black frames')
    if longest >= profile['fps'] * 2:
        errors.append('frozen sequence >= 2 seconds (requires review)')
    return dict(ok=not errors, errors=errors, decoded_frames=count, black_frames=black,
                repeated_frames=frozen, longest_repeat_frames=longest, **info)


def normalize(config):
    profile = config['profile']
    rows = []
    for item in config['clips']:
        raw = Path(item['path'])
        info = probe(raw)
        start, end = item['start_seconds'], item['end_seconds']
        if start < 0 or end <= start or end > info['duration'] + 1e-6:
            raise ValueError('Requested clip is outside source media')
        # Explicit frame-boundary cuts; no implicit padding or interpolation.
        cut_mode = item.get('cut_mode', 'strict_native_frame')
        if cut_mode not in ('strict_native_frame','source_pts'):
            raise ValueError('Unknown cut mode')
        if cut_mode == 'strict_native_frame' and any(abs(t * info['fps'] - round(t * info['fps'])) > 1e-5 for t in (start, end)):
            raise ValueError('Clip boundary is not on a native frame')
        timing = None
        if cut_mode == 'source_pts':
            with av.open(str(raw)) as c:
                pts = [float(f.pts*f.time_base) for f in c.decode(video=0)]
            if any(b <= a for a,b in zip(pts,pts[1:])):
                raise ValueError('Non-monotonic source PTS')
            kept = [p for p in pts if start <= p < end]
            if not kept:
                raise ValueError('No source frames in requested interval')
            pts_path = Path('data/interim/timestamps') / (sha256(raw)+'.json')
            atomic_json(pts_path,pts)
            timing = dict(cut_mode=cut_mode,first_kept_pts=kept[0],last_kept_pts=kept[-1],
                start_shift_seconds=kept[0]-start,source_frames_kept=len(kept),
                pts_path=pts_path.as_posix(),pts_sha256=sha256(pts_path),
                min_frame_interval=min(np.diff(pts)),max_frame_interval=max(np.diff(pts)),
                note='trim on source PTS, reset to first kept PTS, resample to CFR; no tick-accurate frame correspondence asserted')
        digest = sha256(raw)
        validate_annotation_target(item)
        label = normalize_label(item.get('annotation'))
        spec = json.dumps(dict(raw=digest, item=item, profile=profile, version=__version__), sort_keys=True)
        cid = hashlib.sha256(spec.encode()).hexdigest()[:24]
        out = Path('data/processed/videos') / (cid + '.mp4')
        out.parent.mkdir(parents=True, exist_ok=True)
        cache = out.with_suffix('.cache.json')
        cached = json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {}
        if not out.exists() or cached.get('sha256') != sha256(out):
            tmp = out.with_suffix('.tmp.mp4')
            vf = (f"trim=start={start}:end={end},setpts=PTS-STARTPTS,"
                  f"fps={profile['fps']},scale={profile['width']}:{profile['height']}:force_original_aspect_ratio=decrease,"
                  f"pad={profile['width']}:{profile['height']}:(ow-iw)/2:(oh-ih)/2,setsar=1")
            cmd = [imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-y',
                   '-i', str(raw), '-vf', vf, '-an', '-c:v', 'libx264', '-crf', '18',
                   '-pix_fmt', 'yuv420p', '-t', str(end-start), '-movflags', '+faststart', str(tmp)]
            subprocess.run(cmd, check=True)
            tmp.replace(out)
            atomic_json(cache, dict(sha256=sha256(out), spec_sha256=hashlib.sha256(spec.encode()).hexdigest()))
        qc = validate_video(out, profile, end-start)
        atomic_json(Path('data/reports/qc') / (cid + '.json'), qc)
        if not qc['ok']:
            raise ValueError(f'Quarantined from manifest: {out}: {qc["errors"]}')
        receipt = raw.with_suffix(raw.suffix + '.receipt.json')
        retrieved = json.loads(receipt.read_text(encoding='utf-8'))['retrieved_at'] if receipt.exists() else None
        origin, rate = item.get('tick_origin'), item.get('tick_rate')
        if (origin is not None or item.get('events')) and item.get('alignment_status') != 'verified':
            raise ValueError('Tick mapping/event slicing requires verified alignment evidence')
        st, et = ticks(start, end, origin, rate)
        # Export event slices only if time alignment is supported by explicit source mapping.
        events = []
        for event_path in item.get('events', []):
            if st is None:
                raise ValueError('Cannot align events without tick origin and rate')
            table = pq.read_table(event_path)
            records = [dict(r, clip_seconds=(r['tick']-st)/rate) for r in table.to_pylist() if st <= r['tick'] < et]
            dest = Path('data/processed/events') / (cid + '_' + Path(event_path).stem + '.jsonl')
            write_jsonl(dest, records)
            events.append(dict(path=dest.as_posix(), sha256=sha256(dest), count=len(records), raw_path=event_path,
                               raw_sha256=sha256(event_path)))
        pseudo = hashlib.sha256((item.get('player_identity_scope','unknown') + ':' + item['player_id']).encode()).hexdigest() if item.get('player_id') else None
        row = {k: item.get(k) for k in ('source', 'source_record_id', 'source_url', 'source_revision', 'game',
                'game_build', 'match_id', 'player_identity_scope', 'session_id', 'map', 'perspective',
                'license_ref', 'usage_status')}
        row.update(schema_version='0.2.0', clip_id=cid, retrieved_at=retrieved, raw_path=raw.as_posix(),
                   raw_sha256=digest, video_sha256=sha256(out), video_path=out.as_posix(),
                   player_id_pseudo=pseudo, start_seconds=start, end_seconds=end, start_tick=st,
                   end_tick=et, tick_rate=rate, native_fps=info['fps'], output_fps=profile['fps'],
                   width=profile['width'], height=profile['height'], duration_seconds=end-start,
                   processing_version=__version__, transformations=['trim_half_open','reset_pts','fps_drop_or_repeat_no_interpolation','scale_preserve_aspect_pad','remove_audio','h264_crf18'],
                   events=events, alignment_status=item.get('alignment_status','unknown'),
                   source_sidecars=[dict(path=p, sha256=sha256(p)) for p in item.get('source_sidecars', [])],
                   training_eligibility=item.get('training_eligibility','review_required'),
                   renderer_settings=item.get('renderer_settings'), **label)
        if timing is not None:
            row['source_timing'] = timing
        existing = next((r for r in rows if r['video_sha256'] == row['video_sha256']), None)
        if existing:
            if any(existing[k] != row[k] for k in ('label','cheat_types','label_scope','evidence_ref')):
                raise ValueError('Conflicting annotations for duplicate video; resolve before publication')
            existing.setdefault('duplicate_provenance', []).append(dict(source=row['source'], source_record_id=row['source_record_id']))
        else:
            rows.append(row)
    rows = assign_groups(rows)
    write_jsonl('data/processed/manifest.jsonl', rows)
    return rows
