"""Per-process render context. Absent an environment job, preserve the pilot CLI."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOB_PATH = os.environ.get('PNW_RENDER_JOB')
JOB = json.loads(Path(JOB_PATH).read_text(encoding='utf-8')) if JOB_PATH else None
MATCH = 'g161-n-20240103233204733122351_de_dust2'
CLIENT = Path(JOB['client_root']) if JOB else ROOT / 'data/cs2-archive/1.39.8.3'
HLAE = Path(JOB['hlae_root']) if JOB else ROOT / 'vendor/hlae-2.153.1'
DEMO = Path(JOB['demo']) if JOB else ROOT / 'data/full_demo_pilot/demos' / MATCH / (MATCH + '.dem')
BASE = Path(JOB['base']) if JOB else ROOT / 'data/full-demo-10pov' / MATCH
RAW = CLIENT / 'game/csgo/csdm/movie'
ENGINE_LOG = CLIENT / 'game/csgo/csdm/console.log'
NATIVE_FPS = JOB['native_fps'] if JOB else 32
OUTPUT_FPS = JOB['output_fps'] if JOB else 30
WIDTH = JOB.get('width',1280) if JOB else 1280
HEIGHT = JOB.get('height',720) if JOB else 720
STOP_TICK = JOB['stop_tick'] if JOB else 152205
SOURCE_SHA256 = JOB['source_demo_sha256'] if JOB else '13d185da420ae1f1eaa17f8247a2e926da39c98675c43f11863f43a12f57eebc'
MINIMUM_FREE_GIB = JOB['minimum_free_gib'] if JOB else 50
LOADING_REFERENCE = Path(JOB['loading_reference']) if JOB else BASE / '_work/p03_0000_review_0.png'


def spectator_command(controller):
    adapter = JOB['profile']['adapter'] if JOB else 'dec2023_spectator_bridge'
    if adapter == 'native_spec_player':
        return f'spec_player {int(controller)}'
    return f'spec_prev "spec_player {int(controller)}"'
