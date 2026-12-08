"""Export the ten-player tick plan for CS Demo Manager's video CLI."""
from pathlib import Path

from .acquire import atomic_json
from .render_jobs import load_json


def write_player_configs(job):
    base = Path(job['base'])
    manifest = load_json(base / 'manifest.json')
    for player in manifest['players']:
        folder = base / 'csdm' / f"player-{player['number']:02d}"
        sequences = []
        for number, chunk in enumerate(player['chunks'], 1):
            sequences.append({
                'number': number, 'startTick': chunk['start_tick'], 'endTick': chunk['end_tick'],
                'playerCameras': [{'tick': chunk['start_tick'], 'playerSteamId': player['steamid'],
                                   'playerName': player['name']}],
                'playersOptions': [], 'cameras': [], 'showXRay': False, 'recordAudio': True,
                'showOnlyDeathNotices': False, 'deathNoticesDuration': 5,
                'showAssists': True, 'playerVoicesEnabled': False,
            })
        atomic_json(folder / 'record.json', {
            'demoPath': job['demo'], 'outputFolderPath': str(folder),
            'recordingSystem': 'CS', 'recordingOutput': 'video', 'encoderSoftware': 'FFmpeg',
            'width': job['width'], 'height': job['height'], 'framerate': job['output_fps'],
            'closeGameAfterRecording': True, 'concatenateSequences': True,
            'outputFileName': f"player-{player['number']:02d}",
            'ffmpegSettings': {
                'videoContainer': 'mp4', 'videoCodec': 'libx264', 'audioCodec': 'aac',
                'audioBitrate': 128, 'constantRateFactor': 18, 'customLocationEnabled': False,
                'customExecutableLocation': '', 'inputParameters': '', 'outputParameters': '',
            },
            'sequences': sequences,
        })
