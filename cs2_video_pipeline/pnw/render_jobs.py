"""Version routing, immutable job identity and resumable native-render inputs."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from .acquire import atomic_json, sha256
from .demo_framing import inspect_demo
from .demo_header import read_header

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'configs/render-pipeline.json'


class NeedsInput(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now().astimezone().isoformat()


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def absolute(path):
    value = Path(path)
    return (value if value.is_absolute() else ROOT / value).resolve()


def load_config(path=DEFAULT_CONFIG):
    config = load_json(path)
    if config.get('schema_version') != 1:
        raise ValueError('Unsupported render pipeline configuration.')
    for key in ('output_root', 'archive_root', 'versions', 'profiles', 'hlae_root', 'depot_downloader'):
        config[key] = str(absolute(config[key]))
    config.setdefault('width',1280);config.setdefault('height',720)
    if (config['output_fps'], config['native_fps']) not in ((30,32),(60,64)):
        raise ValueError('Supported native/output FPS pairs: 32/30 and 64/60.')
    if (config['width'],config['height']) not in ((1280,720),(1920,1080)):
        raise ValueError('Supported resolutions: 1280x720 and 1920x1080.')
    if config['expected_players'] != 10:
        raise ValueError('This pipeline requires exactly ten human player identities.')
    if any(config[key] <= 0 for key in ('minimum_free_gib', 'download_reserve_gib', 'max_attempts', 'max_stalled_attempts')):
        raise ValueError('Disk and retry limits must be positive.')
    return config


@contextmanager
def exclusive_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if handle.seek(0, 2) == 0:
            handle.write(b'1')
            handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise NeedsInput('busy', f'Another process owns {path}.') from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def discover(inputs):
    result = set()
    for item in inputs:
        path = Path(item).resolve()
        if path.is_dir():
            result.update(p.resolve() for p in path.rglob('*.dem') if p.is_file())
        elif path.is_file() and path.suffix.lower() == '.dem':
            result.add(path)
        else:
            raise ValueError(f'DEM file or input directory does not exist: {path}')
    if not result:
        raise ValueError('No DEM files found.')
    return sorted(result)


def route_version(header, config):
    patch = header.get('patch_version')
    if header.get('game') != 'CS2' or not patch:
        raise NeedsInput('unsupported_demo', 'Only complete Source 2 CS2 demos are supported.')
    rows = [v for v in load_json(config['versions']) if str(v['demo_patch_version']) == patch]
    if len(rows) != 1:
        raise NeedsInput('needs_version', f'Patch {patch}: register exactly one build and both depot manifest IDs.')
    version = rows[0]
    if not all(str(version.get(key, '') or '').isdigit() for key in ('main_manifest_id', 'windows_manifest_id')):
        raise NeedsInput('needs_manifests', f'Patch {patch}: missing the common or Windows manifest ID.')
    profile = load_json(config['profiles']).get(patch)
    if not profile or not profile.get('verified'):
        raise NeedsInput('needs_adapter', f'Patch {patch}: no verified camera/render profile. No fallback build will be used.')
    if profile.get('adapter') not in ('dec2023_spectator_bridge', 'native_spec_player'):
        raise NeedsInput('needs_adapter', 'Unsupported spectator adapter.')
    if not re.fullmatch('[0-9a-f]{64}', profile.get('client_sha256', '')) or profile.get('tick_rate') != 64:
        raise NeedsInput('needs_adapter', 'The profile needs an exact DLL hash and a verified 64-tick timeline.')
    if header.get('map_name'):
        reference = profile.get('loading_references', {}).get(header['map_name'])
        if not reference:
            raise NeedsInput('needs_loading_reference', f"Patch {patch}, map {header['map_name']}: register the correct map loading-logo reference.")
        profile = dict(profile, loading_reference=reference)
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', version['game_patch']):
        raise ValueError('Invalid game_patch in version registry.')
    client = absolute(version.get('installed_client_root') or Path(config['archive_root']) / version['game_patch'])
    if not client.is_relative_to(Path(config['archive_root'])):
        raise NeedsInput('unsafe_archive', 'Historical client must live under archive_root, outside the normal Steam installation.')
    return version, profile, client


def inspect_source(path):
    path = Path(path).resolve()
    with path.open('rb') as stream:
        header, _ = read_header(stream)
    if header.get('game') != 'CS2':
        raise NeedsInput('unsupported_demo', f'Not a CS2 demo: {path}')
    framing = inspect_demo(path)
    ticks = framing['file_info']['playback_ticks']
    seconds = framing['file_info']['playback_seconds']
    if abs(ticks / seconds - 64) > .1:
        raise NeedsInput('unsupported_tick_rate', 'Only verified 64-tick demos are supported.')
    return {'path': str(path), 'sha256': sha256(path), 'bytes': path.stat().st_size,
            'header': header, 'stop_tick': ticks, 'framing': framing}


def job_path(source, config):
    stem = re.sub(r'[^\w.-]', '_', Path(source['path']).stem)[:90].strip(' .') or 'demo'
    variant=f"__{config['height']}p{config['output_fps']}" if config.get('variant_id') else ''
    suffix = variant+(f"__probe{config['probe_seconds']}s" if config.get('probe_seconds') else '')
    return Path(config['output_root']) / f"{stem}__{source['sha256'][:12]}{suffix}"


def validate_client(client, version, profile, map_name=None):
    client = Path(client)
    required = ['game/bin/win64/cs2.exe', 'game/bin/win64/engine2.dll',
                'game/csgo/bin/win64/client.dll', 'game/csgo/gameinfo.gi', 'game/csgo/steam.inf',
                'game/csgo/pak01_dir.vpk']
    if map_name:
        if not re.fullmatch(r'[A-Za-z0-9_-]+', map_name):
            raise NeedsInput('needs_map', 'Custom/workshop map paths require an explicit tested map adapter.')
        required.append(f'game/csgo/maps/{map_name}.vpk')
    missing = [name for name in required if not (client / name).is_file()]
    if missing:
        raise NeedsInput('needs_download', 'Missing archived files: ' + ', '.join(missing))
    info = dict(line.split('=', 1) for line in (client / 'game/csgo/steam.inf').read_text().splitlines() if '=' in line)
    if info.get('PatchVersion') != version['game_patch'] or info.get('ClientVersion') != version['client_version']:
        raise NeedsInput('wrong_build', 'Archived steam.inf does not match the DEM version registry.')
    digest = sha256(client / 'game/csgo/bin/win64/client.dll')
    if digest != profile['client_sha256']:
        raise NeedsInput('needs_adapter', 'Archived client.dll does not match the verified spectator adapter.')
    return {'patch': info['PatchVersion'], 'client_sha256': digest, 'checked_at': now()}


def plan(inputs, config):
    rows = []
    for path in discover(inputs):
        row = {'input': str(path)}
        try:
            source = inspect_source(path)
            row.update(source=source, output=str(job_path(source, config)))
            version, profile, client = route_version(source['header'], config)
            row.update(version=version, profile=profile, client_root=str(client), status='ready')
            try:
                row['client_validation'] = validate_client(client, version, profile, source['header']['map_name'])
            except NeedsInput as error:
                row.update(status=error.status, message=str(error))
        except (NeedsInput, ValueError) as error:
            row.update(status=getattr(error, 'status', 'invalid_demo'), message=str(error))
        rows.append(row)
    return {'schema_version': 1, 'created_at': now(), 'output_fps': config['output_fps'],
            'native_fps': config['native_fps'], 'width': config['width'], 'height': config['height'], 'demos': rows}


def prepare_job(row, config):
    """Copy the original into the job so legacy sidecars never touch the input."""
    base = Path(row['output'])
    path = base / 'job.json'
    if path.exists():
        old = load_json(path)
        if old['source_demo_sha256'] != row['source']['sha256']:
            raise ValueError('Job identity changed.')
        binding = ('adapter', 'client_sha256', 'tick_rate', 'loading_reference')
        version_binding = ('steam_app_id', 'main_depot_id', 'windows_depot_id',
                           'main_manifest_id', 'windows_manifest_id', 'client_version', 'game_patch')
        if (old['client_root'] != row['client_root']
                or any(old['profile'].get(key) != row['profile'].get(key) for key in binding)
                or any(old['version'].get(key) != row['version'].get(key) for key in version_binding)
                or old['output_fps'] != config['output_fps'] or old.get('probe_seconds') != config.get('probe_seconds')
                or old.get('pilot_control') != config.get('pilot_control')):
            raise NeedsInput('profile_changed', 'Existing job uses a different client/profile. Keep its outputs and use a new output root.')
        for key,default in [('width',1280),('height',720),('native_fps',32),('video_bitrate_kbps',None),('max_batch_raw_bytes',None),('max_chunk_seconds',45),('seek_lead_ticks',32),('align_capture_ticks',None),('minimum_capture_tick',128)]:
            if old.get(key,default)!=config.get(key,default):raise NeedsInput('profile_changed',f'Existing job has a different {key}.')
        if not Path(old['demo']).is_file() or sha256(old['demo']) != old['source_demo_sha256']:
            raise NeedsInput('corrupt_input', 'The isolated job DEM was changed or removed.')
        return old
    base.mkdir(parents=True, exist_ok=True)
    (base / '_work').mkdir(exist_ok=True)
    isolated = base / '_input/demo.dem'
    isolated.parent.mkdir(exist_ok=True)
    temp = isolated.with_suffix('.partial')
    shutil.copyfile(row['source']['path'], temp)
    if sha256(temp) != row['source']['sha256']:
        raise NeedsInput('input_changed', 'The original DEM changed during preparation.')
    temp.replace(isolated)
    job = {'schema_version': 1, 'base': str(base), 'demo': str(isolated),
           'source_demo': row['source']['path'], 'source_demo_sha256': row['source']['sha256'],
           'header': row['source']['header'], 'stop_tick': row['source']['stop_tick'],
           'client_root': row['client_root'], 'version': row['version'], 'profile': row['profile'],
           'hlae_root': config['hlae_root'], 'output_fps': config['output_fps'], 'native_fps': config['native_fps'],
           'expected_players': config['expected_players'], 'minimum_free_gib': config['minimum_free_gib'],
           'probe_seconds': config.get('probe_seconds'),
           'pilot_control': config.get('pilot_control'),
           'width':config.get('width',1280),'height':config.get('height',720),
           'video_bitrate_kbps':config.get('video_bitrate_kbps'),
           'max_batch_raw_bytes':config.get('max_batch_raw_bytes'),
           'max_chunk_seconds':config.get('max_chunk_seconds',45),
           'cleanup_failed_native':config.get('cleanup_failed_native',True),
           'minimum_capture_tick':config.get('minimum_capture_tick',128),
           'seek_lead_ticks':config.get('seek_lead_ticks',32),'align_capture_ticks':config.get('align_capture_ticks'),
           'loading_reference': str(absolute(row['profile']['loading_reference'])), 'created_at': now()}
    atomic_json(path, job)
    return job


def prepare_timelines(job):
    """Track Steam identity and controller handles independently of reconnect UID."""
    import pandas as pd
    from demoparser2 import DemoParser
    base = Path(job['base'])
    cache = base / 'timeline-receipt.json'
    if cache.exists():
        receipt = load_json(cache)
        if receipt.get('source_demo_sha256') == job['source_demo_sha256'] and all(
                (base / f['name']).is_file() and sha256(base / f['name']) == f['sha256'] for f in receipt['files']):
            return receipt
    parser = DemoParser(job['demo'])
    field = 'CCSPlayerPawn.m_hController'
    frame = parser.parse_ticks(['team_num', 'is_alive', 'user_id', field])
    required = {'tick', 'steamid', 'name', 'team_num', 'is_alive', 'user_id', field}
    if not required.issubset(frame.columns):
        raise NeedsInput('needs_parser', 'The parser did not expose the required controller/timeline fields.')
    frame = frame[frame.steamid.notna() & frame.steamid.ne(0)].copy()
    if pd.api.types.is_float_dtype(frame.steamid):
        raise NeedsInput('invalid_identity', 'Steam IDs must retain integer precision.')
    frame['steamid'] = frame.steamid.astype('uint64')
    frame['controller_index'] = frame[field].fillna(16383).astype('int64') & 16383
    active = frame[frame.team_num.isin([2, 3]) & frame.is_alive.fillna(False)
                   & frame.controller_index.between(1, 16382)]
    identities = []
    for sid, group in active.groupby('steamid'):
        first = group.sort_values('tick').iloc[0]
        identities.append({'steamid': str(int(sid)), 'name': str(first['name']),
                           'first_tick': int(first['tick']), 'first_user_id': int(first['user_id'])})
    identities.sort(key=lambda p: (p['first_user_id'], p['steamid']))
    if len(identities) != job['expected_players']:
        raise NeedsInput('needs_players', f"Expected ten human players; found {len(identities)}. Do not guess which substitutes/bots to keep.")
    for number, player in enumerate(identities, 1):
        player['number'] = number
    frame = frame[frame.steamid.isin([int(p['steamid']) for p in identities])]
    if frame.duplicated(['tick', 'steamid']).any():
        raise NeedsInput('ambiguous_timeline', 'More than one pawn for a Steam identity on the same tick.')
    for name, columns in [('player-timeline', ['team_num', 'is_alive', 'user_id', 'tick', 'steamid', 'name']),
                           ('controller-timeline', ['tick', 'steamid', 'user_id', 'controller_index'])]:
        temp = base / (name + '.partial.parquet')
        frame[columns].to_parquet(temp, index=False)
        temp.replace(base / (name + '.parquet'))
    atomic_json(base / 'players.json', identities)
    files = [{'name': name, 'sha256': sha256(base / name)} for name in
             ('player-timeline.parquet', 'controller-timeline.parquet', 'players.json')]
    receipt = {'source_demo_sha256': job['source_demo_sha256'], 'created_at': now(), 'files': files,
               'players': len(identities), 'rows': len(frame), 'controller_field': field}
    atomic_json(cache, receipt)
    return receipt
