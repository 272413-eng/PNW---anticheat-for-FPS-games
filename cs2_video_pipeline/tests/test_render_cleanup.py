import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pnw.acquire import atomic_json,sha256
from pnw.render_cleanup import plan_cleanup,apply_plan
from tests.test_xguardian_collection import demo


class CleanupTests(unittest.TestCase):
    def setUp(self):
        parent=Path(__file__).resolve().parents[1]/'data/testtmp';parent.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=parent);self.root=Path(self.temp.name).resolve()
        self.assertTrue(self.root.is_relative_to(parent.resolve()))
        self.client=self.root/'client';self.raw=self.client/'game/csgo/csdm/movie'
        self.folder=self.raw/'2026_11_03_01_02_03';self.folder.mkdir(parents=True)
        self.jobs=self.root/'jobs';base=self.jobs/'match';(base/'_work').mkdir(parents=True)
        self.source=self.root/'original.dem';self.source.write_bytes(demo(13983))
        self.video=base/'_work/chunk.mp4';self.video.write_bytes(b'fixture-video-bytes')
        self.encoded='pnw10_1234567_p01_c0000';self.pending='pnw10_1234568_p01_c0001'
        for prefix in [self.encoded,self.pending]:
            (self.folder/(prefix+'0000.tga')).write_bytes(b'fixture-frame')
            (self.folder/(prefix+'.wav')).write_bytes(b'fixture-audio')
        (self.folder/'unknown.jpg').write_bytes(b'keep')
        (self.folder/'protected.dem').write_bytes(b'keep-original')
        state=dict(source_demo_sha256=sha256(self.source),demo=str(self.source),players=[dict(status='pending',chunks=[dict(prefix=self.encoded,status='encoded',video=str(self.video),
            validation=dict(full_decode_ok=True,bytes=self.video.stat().st_size,sha256=sha256(self.video)))])])
        atomic_json(base/'manifest.json',state)
        (base/'_work/schedule.xml').write_text(f'<commandSystem><commands><c tick="1">startmovie {self.pending} raw framerate 32</c></commands></commandSystem>')

    def tearDown(self):self.temp.cleanup()

    def plan(self,discard=False):return plan_cleanup(self.client,[self.jobs],discard,min_age_seconds=0)

    def test_default_preserves_unencoded_and_unknown_and_deletes_only_redundant_raw(self):
        plan=self.plan();self.assertEqual(plan['delete_files'],2)
        result=apply_plan(plan,self.root/'receipt.json')
        self.assertEqual(result['deleted_files'],2)
        self.assertTrue((self.folder/(self.pending+'0000.tga')).exists())
        self.assertTrue(self.video.exists());self.assertTrue(self.source.exists())
        self.assertTrue((self.folder/'protected.dem').exists());self.assertTrue((self.folder/'unknown.jpg').exists())

    def test_discard_unfinished_works_only_with_unchanged_original_and_keeps_mp4(self):
        plan=self.plan(True);self.assertEqual(plan['delete_files'],4)
        result=apply_plan(plan,self.root/'receipt.json');self.assertEqual(result['deleted_files'],4)
        self.assertTrue(self.source.exists());self.assertTrue(self.video.exists())
        self.assertEqual(json.loads((self.root/'receipt.json').read_text())['status'],'finished')

    def test_changed_source_and_escape_are_rejected_before_any_deletion(self):
        plan=self.plan(True);bad=copy.deepcopy(plan);bad['files'][-1]['relative']='../../outside.tga'
        with self.assertRaises(ValueError):apply_plan(bad,self.root/'receipt.json')
        self.assertTrue((self.folder/(self.encoded+'0000.tga')).exists())
        self.source.write_bytes(b'changed-original')
        with self.assertRaises(ValueError):apply_plan(plan,self.root/'receipt.json')
        self.assertEqual(self.plan(True)['delete_files'],0)

    def test_live_client_refuses_cleanup_and_changed_frame_is_skipped(self):
        class Proc:info=dict(pid=1,name='cs2.exe',exe=str(self.client/'game/bin/win64/cs2.exe'),cmdline=[])
        with patch('pnw.render_cleanup.psutil.process_iter',return_value=[Proc()]):
            with self.assertRaises(RuntimeError):self.plan(True)
        plan=self.plan(True);target=self.raw/plan['files'][0]['relative'];target.write_bytes(b'newer frame')
        result=apply_plan(plan,self.root/'receipt.json');self.assertEqual(result['skipped_changed'],1);self.assertTrue(target.exists())

    def test_automatic_failure_cleanup_is_restricted_to_its_own_job(self):
        from pnw.render_pipeline import cleanup_native_job
        other='pnw10_7654321_p02_c0000';other_file=self.folder/(other+'0000.tga');other_file.write_bytes(b'other-job')
        result=cleanup_native_job(dict(client_root=str(self.client),base=str(self.jobs/'match')),discard_unencoded=True)
        self.assertEqual(result['deleted_files'],4);self.assertTrue(other_file.exists())
        self.assertTrue(self.video.exists());self.assertTrue(self.source.exists())


if __name__=='__main__':unittest.main()
