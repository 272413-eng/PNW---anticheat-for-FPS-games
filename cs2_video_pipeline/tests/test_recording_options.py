import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pnw.csdm_export import write_player_configs
from pnw.render_jobs import job_path, load_config
from pnw.render_pipeline import main


class RecordingOptionsTests(unittest.TestCase):
    def test_detached_worker_receives_the_requested_profile(self):
        with tempfile.TemporaryDirectory() as td:
            config = load_config()
            config['output_root'] = td
            with patch('pnw.render_pipeline.load_config', return_value=config), \
                 patch('pnw.render_pipeline.subprocess.Popen') as launch:
                launch.return_value.pid = 123
                main(['run', 'match.dem', '--background', '--resolution', '1920x1080', '--fps', '60'])
            command = launch.call_args.args[0]
            self.assertEqual(command[command.index('--resolution') + 1], '1920x1080')
            self.assertEqual(command[command.index('--fps') + 1], '60')
            self.assertEqual((config['width'], config['height'], config['native_fps']), (1920, 1080, 64))
            source = {'path': 'match.dem', 'sha256': 'a' * 64}
            self.assertTrue(job_path(source, config).name.endswith('__1080p60'))
            self.assertNotEqual(job_path(source, config), job_path(source, load_config()))

    def test_csdm_configs_keep_player_identity_ticks_and_capture_settings(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            players = [{
                'number': n, 'steamid': str(76561199000000000 + n), 'name': f'P{n}',
                'chunks': [{'start_tick': 1200, 'end_tick': 1840}, {'start_tick': 2000, 'end_tick': 2640}],
            } for n in range(1, 11)]
            (folder / 'manifest.json').write_text(json.dumps({'players': players}))
            write_player_configs({'base': td, 'demo': str(folder / 'my demo.dem'),
                                  'width': 1920, 'height': 1080, 'output_fps': 60})
            configs = sorted(folder.glob('csdm/*/record.json'))
            self.assertEqual(len(configs), 10)
            for player, path in zip(players, configs):
                values = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual((values['width'], values['height'], values['framerate']), (1920, 1080, 60))
                self.assertEqual(Path(values['outputFolderPath']), path.parent)
                for seq, chunk in zip(values['sequences'], player['chunks'], strict=True):
                    self.assertEqual((seq['startTick'], seq['endTick']), (chunk['start_tick'], chunk['end_tick']))
                    self.assertEqual(seq['playerCameras'][0]['playerSteamId'], player['steamid'])
                    self.assertFalse(seq['showXRay'])
