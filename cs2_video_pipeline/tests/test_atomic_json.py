import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from pnw.acquire import atomic_json


class AtomicJsonTests(unittest.TestCase):
    def test_transient_windows_lock_preserves_old_snapshot_until_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'live-metrics.json'
            atomic_json(target, {'old': True})
            replace = os.replace
            calls = []

            def locked_twice(source, destination):
                calls.append(source)
                if len(calls) <= 2:
                    self.assertEqual(json.loads(target.read_text()), {'old': True})
                    raise PermissionError('Windows reader holds target')
                replace(source, destination)

            with patch('pnw.acquire.os.replace', side_effect=locked_twice), patch('pnw.acquire.time.sleep'):
                atomic_json(target, {'new': 'zażółć'})
            self.assertEqual(len(calls), 3)
            self.assertEqual(json.loads(target.read_text(encoding='utf-8')), {'new': 'zażółć'})
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])

    def test_persistent_lock_raises_and_preserves_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'state.json'
            atomic_json(target, {'old': True})
            with patch('pnw.acquire.os.replace', side_effect=PermissionError('denied')) as replace, patch('pnw.acquire.time.sleep'):
                with self.assertRaises(PermissionError):
                    atomic_json(target, {'new': True})
            self.assertEqual(replace.call_count, 6)
            self.assertEqual(json.loads(target.read_text()), {'old': True})
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])

    def test_concurrent_writers_use_separate_temporary_files(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'state.json'
            barrier = threading.Barrier(2)
            replace = os.replace
            temporary_paths = []
            observed = threading.Lock()

            def overlapping_replace(source, destination):
                with observed:
                    first_attempt = source not in temporary_paths
                    if first_attempt:
                        temporary_paths.append(source)
                if first_attempt:
                    barrier.wait(timeout=5)
                replace(source, destination)

            with patch('pnw.acquire.os.replace', side_effect=overlapping_replace):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(atomic_json, target, {'writer': i}) for i in range(2)]
                    for future in futures:
                        future.result(timeout=10)
            self.assertEqual(len(set(temporary_paths)), 2)
            self.assertIn(json.loads(target.read_text())['writer'], (0, 1))
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])

    def test_other_io_failures_are_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('pnw.acquire.os.replace', side_effect=OSError('disk failure')) as replace, patch('pnw.acquire.time.sleep') as sleep:
                with self.assertRaises(OSError):
                    atomic_json(Path(directory) / 'state.json', {})
            replace.assert_called_once()
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
