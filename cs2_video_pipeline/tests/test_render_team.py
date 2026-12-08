from functools import partial
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
from pnw.render_specs import PROFILES,frame_batches
from pnw.render_team import distribute,task_id,worker_config
from pnw.xguardian_bounded import directory_bytes
from pnw.team_server import Handler


class TeamTests(unittest.TestCase):
    def test_four_worker_coverage_no_duplicate_baseline_and_same_five_match_matrix(self):
        records=[dict(sha256=f'{i:064x}',seconds=1200+i*20,source_positive=i==3,bytes=100000000) for i in range(33)]
        plan=distribute(records)
        self.assertEqual(len(plan['workers']),4)
        baseline=[j for w in plan['workers'] for j in w['jobs'] if j['variant']=='720p30']
        self.assertEqual({j['sha256'] for j in baseline},{r['sha256'] for r in records})
        self.assertEqual(len(baseline),len(records))
        main=plan['workers'][0]
        self.assertEqual(len(main['jobs']),20)
        for digest in plan['benchmark_sha256']:
            self.assertEqual({j['variant'] for j in main['jobs'] if j['sha256']==digest},set(PROFILES))
        self.assertTrue(any(j['source_positive'] for j in main['jobs']))
        self.assertEqual(len({j['job_id'] for w in plan['workers'] for j in w['jobs']}),sum(len(w['jobs']) for w in plan['workers']))
        self.assertTrue(all(w['estimated_required_bytes']<=400_000_000_000 for w in plan['workers']))

    def test_oversized_comparison_is_rejected_instead_of_exceeding_budget(self):
        records=[dict(sha256=f'{i:064x}',seconds=7200,source_positive=i==0,bytes=1000) for i in range(10)]
        with self.assertRaises(ValueError):distribute(records,10)

    def test_bounded_native_batches_cover_all_chunks_without_overlap(self):
        chunks=[dict(number=i,start_tick=i*2000,end_tick=i*2000+1920) for i in range(7)]
        for profile in PROFILES.values():
            batches=frame_batches(chunks,profile['width'],profile['height'],profile['native_fps'],24_000_000_000)
            self.assertEqual([c['number'] for b in batches for c in b],list(range(7)))
            for batch in batches:
                size=sum((c['end_tick']-c['start_tick'])/64*profile['native_fps']*profile['width']*profile['height']*4*1.05 for c in batch)
                self.assertLessEqual(size,24_000_000_000)
        with self.assertRaises(ValueError):frame_batches(chunks,1920,1080,64,1000)

    def test_volatile_capture_scan_tolerates_frame_cleanup_but_static_scan_does_not(self):
        with patch('pnw.xguardian_bounded.os.walk',return_value=[('unused',[],['deleted.tga'])]),patch('pathlib.Path.lstat',side_effect=FileNotFoundError):
            self.assertEqual(directory_bytes('unused',volatile=True),0)
            with self.assertRaises(FileNotFoundError):directory_bytes('unused')

    def test_capture_scan_uses_one_stat_when_renderer_deletes_a_frame(self):
        from types import SimpleNamespace
        import stat
        info=SimpleNamespace(st_mode=stat.S_IFREG,st_size=123,st_file_attributes=0)
        with patch('pnw.xguardian_bounded.os.walk',return_value=[('unused',[],['frame.tga'])]),patch('pathlib.Path.lstat',side_effect=[info,PermissionError('delete pending')]) as seen:
            self.assertEqual(directory_bytes('unused',volatile=True),123)
            self.assertEqual(seen.call_count,1)

    def test_delete_pending_is_retried_but_persistent_permission_is_not_ignored(self):
        from types import SimpleNamespace
        import stat
        info=SimpleNamespace(st_mode=stat.S_IFREG,st_size=123,st_file_attributes=0)
        with patch('pnw.xguardian_bounded.os.walk',return_value=[('unused',[],['frame.tga'])]),patch('pathlib.Path.lstat',side_effect=[PermissionError('delete pending'),info]),patch('pnw.xguardian_bounded.time.sleep'):
            self.assertEqual(directory_bytes('unused',volatile=True),123)
        with patch('pnw.xguardian_bounded.os.walk',return_value=[('unused',[],['frame.tga'])]),patch('pathlib.Path.lstat',side_effect=PermissionError('denied')),patch('pnw.xguardian_bounded.time.sleep'):
            with self.assertRaises(PermissionError):directory_bytes('unused',volatile=True)
            with self.assertRaises(PermissionError):directory_bytes('unused')

    def test_http_release_cannot_expose_unassigned_files_or_source_tree(self):
        parent=Path(__file__).resolve().parents[1]/'data/testtmp';parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as td:
            root=Path(td).resolve();self.assertTrue(root.is_relative_to(parent.resolve()))
            (root/'release.json').write_text('{}');(root/'secret.txt').write_text('private')
            server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=td));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/release.json') as r:self.assertEqual(r.read(),b'{}')
                for path in ['secret.txt','../secret.txt','%2e%2e/secret.txt','']:
                    with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/{path}')
            finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
