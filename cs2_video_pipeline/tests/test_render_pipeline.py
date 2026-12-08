import copy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from pnw.acquire import atomic_json, sha256
from pnw.render_jobs import (NeedsInput, discover, inspect_source, job_path, load_config,
                             prepare_job, prepare_timelines, route_version, validate_client)
from pnw.render_pipeline import downloader_command, verify_outputs


def vint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    return bytes(result + bytes([value]))


def cmd(command, tick, payload=b''):
    return vint(command) + vint(tick) + vint(len(payload)) + payload


def demo(patch=13983, ticks=640):
    header = b'\x10' + vint(patch) + b'\x2a\x08de_dust2'
    info = b'\x0d' + struct.pack('<f', ticks / 64) + b'\x10' + vint(ticks) + b'\x18' + vint(ticks)
    return b'PBDEMS2\0' + b'\0' * 8 + cmd(1, 0, header) + cmd(0, ticks) + cmd(2, ticks, info)


class RoutingTests(unittest.TestCase):
    def test_exact_patch_mapping_unknown_and_missing_manifest(self):
        config = load_config()
        version, profile, _ = route_version({'game': 'CS2', 'patch_version': '13983'}, config)
        self.assertEqual(version['main_manifest_id'], '5428448140601367231')
        self.assertEqual(profile['adapter'], 'dec2023_spectator_bridge')
        for patch_id, expected in [('13978', 'needs_manifests'), ('99999', 'needs_version')]:
            with self.assertRaises(NeedsInput) as raised:
                route_version({'game': 'CS2', 'patch_version': patch_id}, config)
            self.assertEqual(raised.exception.status, expected)

    def test_unverified_adapter_is_never_used(self):
        config = load_config()
        version = {'demo_patch_version': '12345', 'main_manifest_id': '111', 'windows_manifest_id': '222'}
        with patch('pnw.render_jobs.load_json', side_effect=[[version], {'12345': {'verified': False}}]):
            with self.assertRaises(NeedsInput) as raised:
                route_version({'game': 'CS2', 'patch_version': '12345'}, config)
        self.assertEqual(raised.exception.status, 'needs_adapter')

    def test_loading_logo_is_never_reused_for_another_map(self):
        config = load_config()
        with self.assertRaises(NeedsInput) as raised:
            route_version({'game': 'CS2', 'patch_version': '13983', 'map_name': 'de_inferno'}, config)
        self.assertEqual(raised.exception.status, 'needs_loading_reference')

    def test_complete_framing_and_content_based_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / 'same.dem'
            path.write_bytes(demo())
            first = inspect_source(path)
            config = load_config()
            self.assertEqual(first['header']['patch_version'], '13983')
            self.assertEqual(first['stop_tick'], 640)
            first_folder = job_path(first, config)
            path.write_bytes(demo(ticks=1280))
            self.assertNotEqual(first_folder, job_path(inspect_source(path), config))
            config['probe_seconds'] = 10
            self.assertNotEqual(first_folder, job_path(first, config))
            path.write_bytes(demo()[:-1])
            with self.assertRaises(ValueError):
                inspect_source(path)

    def test_local_client_wrong_patch_and_wrong_binary_are_rejected(self):
        version, profile, _ = route_version({'game': 'CS2', 'patch_version': '13983'}, load_config())
        with tempfile.TemporaryDirectory() as td:
            client = Path(td)
            required = ['game/bin/win64/cs2.exe', 'game/bin/win64/engine2.dll',
                        'game/csgo/bin/win64/client.dll', 'game/csgo/gameinfo.gi',
                        'game/csgo/steam.inf', 'game/csgo/pak01_dir.vpk', 'game/csgo/maps/de_dust2.vpk']
            for name in required:
                path = client / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'fixture')
            info = client / 'game/csgo/steam.inf'
            info.write_text('PatchVersion=1.00.0.0\nClientVersion=2000227\n')
            with self.assertRaises(NeedsInput) as raised:
                validate_client(client, version, profile, 'de_dust2')
            self.assertEqual(raised.exception.status, 'wrong_build')
            info.write_text('PatchVersion=1.39.8.3\nClientVersion=2000227\n')
            with self.assertRaises(NeedsInput) as raised:
                validate_client(client, version, profile, 'de_dust2')
            self.assertEqual(raised.exception.status, 'needs_adapter')

    def test_downloader_pins_each_manifest_separately_without_password(self):
        config = load_config()
        version, _, client = route_version({'game': 'CS2', 'patch_version': '13983'}, config)
        for depot_key, manifest_key in [('main_depot_id', 'main_manifest_id'), ('windows_depot_id', 'windows_manifest_id')]:
            command = downloader_command(config, version, client, version[depot_key], version[manifest_key], 'test-user')
            self.assertEqual(command[command.index('-manifest') + 1], version[manifest_key])
            self.assertIn('-validate', command)
            self.assertNotIn('-password', command)
            self.assertNotIn('-remember-password', command)


class JobTests(unittest.TestCase):
    def test_input_is_isolated_and_corrupted_checkpoint_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'input.dem'
            source.write_bytes(demo())
            config = load_config()
            config['output_root'] = str(root / 'outputs')
            inspected = inspect_source(source)
            version, profile, client = route_version(inspected['header'], config)
            row = dict(output=str(job_path(inspected, config)), source=inspected,
                       client_root=str(client), version=version, profile=profile)
            job = prepare_job(row, config)
            self.assertNotEqual(Path(job['demo']), source)
            self.assertEqual(sha256(job['demo']), sha256(source))
            Path(job['demo'] + '.json').write_text('[]')
            self.assertFalse(Path(str(source) + '.json').exists())
            self.assertEqual(prepare_job(row, config), job)
            changed=copy.deepcopy(config);changed['minimum_capture_tick']=256
            with self.assertRaises(NeedsInput) as changed_start:
                prepare_job(row,changed)
            self.assertEqual(changed_start.exception.status,'profile_changed')
            Path(job['demo']).write_bytes(b'corrupt')
            with self.assertRaises(NeedsInput):
                prepare_job(row, config)

    def test_reconnect_uses_controller_handle_and_preserves_uint64_ids(self):
        with tempfile.TemporaryDirectory() as td:
            rows = []
            for number in range(1, 11):
                for tick in [1, 2]:
                    rows.append({'tick': tick, 'steamid': 76561199000000000 + number, 'name': f'P{number}',
                                 'team_num': 2, 'is_alive': True,
                                 'user_id': number if tick == 1 else number + 20,
                                 'CCSPlayerPawn.m_hController': 100 * 16384 + number + tick})
            frame = pd.DataFrame(rows)
            job = {'base': td, 'demo': 'fixture.dem', 'source_demo_sha256': 'abc', 'expected_players': 10}
            with patch('demoparser2.DemoParser') as parser:
                parser.return_value.parse_ticks.return_value = frame
                receipt = prepare_timelines(job)
                self.assertEqual(receipt['players'], 10)
                parser.return_value.parse_ticks.assert_called_once()
            controllers = pd.read_parquet(Path(td) / 'controller-timeline.parquet')
            self.assertEqual(controllers.loc[0, 'controller_index'], 2)
            self.assertEqual(controllers.loc[1, 'controller_index'], 3)
            self.assertEqual(int(controllers.loc[0, 'steamid']), 76561199000000001)
            players = json.loads((Path(td) / 'players.json').read_text())
            self.assertEqual([p['number'] for p in players], list(range(1, 11)))
            with patch('demoparser2.DemoParser', side_effect=AssertionError('Cache must avoid parsing')):
                self.assertEqual(prepare_timelines(job), receipt)

    def test_missing_eleventh_player_needs_selection_instead_of_silent_dropping(self):
        with tempfile.TemporaryDirectory() as td:
            frame = pd.DataFrame([{'tick': 1, 'steamid': 76561199000000001, 'name': 'one',
                                   'team_num': 2, 'is_alive': True, 'user_id': 1,
                                   'CCSPlayerPawn.m_hController': 42}])
            with patch('demoparser2.DemoParser') as parser:
                parser.return_value.parse_ticks.return_value = frame
                with self.assertRaises(NeedsInput) as raised:
                    prepare_timelines({'base': td, 'demo': 'fake.dem', 'source_demo_sha256': 'abc', 'expected_players': 10})
            self.assertEqual(raised.exception.status, 'needs_players')


class OutputTests(unittest.TestCase):
    def test_complete_requires_ten_unique_hash_checked_outputs_and_audit_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'source.dem'
            source.write_bytes(b'fixture')
            job = {'base': td, 'source_demo_sha256': sha256(source), 'demo': str(source), 'source_demo': str(source)}
            players = []
            audit = {'chunks': {}}
            for number in range(1, 11):
                output = root / f'{number}.mp4'
                output.write_bytes(f'fixture-video-{number}'.encode())
                players.append({'number': number, 'steamid': str(number), 'output': str(output), 'status': 'complete',
                                'chunks': [{'number': 0}], 'validation': {'full_decode_ok': True,
                                 'sha256': sha256(output), 'decoded_frames': 300, 'seconds': 10}})
                audit['chunks'][f'p{number:02d}_0000'] = {'needs_review': False}
            manifest = {'source_demo_sha256': job['source_demo_sha256'], 'status': 'complete', 'output_fps': 30, 'players': players}
            atomic_json(root / 'manifest.json', manifest)
            atomic_json(root / 'pov-audit.json', audit)
            self.assertEqual(verify_outputs(job)['status'], 'complete')
            audit['chunks']['p01_0000']['needs_review'] = True
            atomic_json(root / 'pov-audit.json', audit)
            self.assertEqual(verify_outputs(job)['status'], 'complete_with_review')
            audit['chunks'].pop('p10_0000')
            atomic_json(root / 'pov-audit.json', audit)
            with self.assertRaises(NeedsInput) as raised:
                verify_outputs(job)
            self.assertEqual(raised.exception.status, 'incomplete_audit')
            atomic_json(root / 'pov-audit.json', {'chunks': {f'p{n:02d}_0000': {'needs_review': False} for n in range(1,11)}})
            (root / '1.mp4').write_bytes(b'corrupt')
            with self.assertRaises(NeedsInput) as raised:
                verify_outputs(job)
            self.assertEqual(raised.exception.status, 'corrupt_output')


if __name__ == '__main__':
    unittest.main()
