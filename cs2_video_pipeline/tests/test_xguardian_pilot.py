import json
from pathlib import Path
import unittest
from unittest.mock import patch
from pnw.acquire import atomic_json,sha256
from pnw.xguardian_bounded import run
from pnw.xguardian_collection import database
from pnw.xguardian_selection import Selection,load_evidence,match_id
from pnw.xguardian_pilot import render_command,settings,run as run_center
from pnw.render_pipeline import check_pilot_control,script
from pnw.render_jobs import NeedsInput
from tests import test_xguardian_bounded as bounded_fixture


class PilotTests(unittest.TestCase):
    def setUp(self):bounded_fixture.BoundedTests.setUp(self)
    def tearDown(self):bounded_fixture.BoundedTests.tearDown(self)

    def test_whole_demo_cap_requires_positive_and_never_labels_other_players(self):
        root=Path(self.config['root'])
        policy=Selection(root,{'game1.dem':[dict(source_label='1',exact_player_identity_verified=False)]},maximum=620000,minimum=300000,positive_reserve=310000)
        result=run(self.config,selection=policy)
        self.assertEqual(result['status'],'sample_complete')
        db=database(root)
        try:sample=policy.summary(db);rows=[json.loads(r[0]) for r in db.execute('SELECT record FROM demos')]
        finally:db.close()
        self.assertTrue(sample['sample_ready']);self.assertLessEqual(sample['demo_bytes'],620000)
        self.assertEqual(len(rows),2);self.assertEqual(sample['positive_matches'],1)
        self.assertTrue(all(r['label']=='unlabeled' for r in rows))
        self.assertEqual(sum(bool(r['source_match_cheating_evidence']) for r in rows),1)
        before=len(self.requests);again=run(self.config,selection=policy)
        self.assertEqual(again['status'],'sample_complete');self.assertEqual(len(self.requests),before)

    def test_missing_cheater_cannot_pass_even_when_size_is_enough(self):
        policy=Selection(self.config['root'],{'missing.dem':[dict(source_label='1')]},maximum=1_000_000,minimum=300000,positive_reserve=100000)
        result=run(self.config,selection=policy)
        self.assertEqual(result['status'],'complete')
        db=database(self.config['root'])
        try:self.assertFalse(policy.summary(db)['sample_ready'])
        finally:db.close()

    def test_receipt_and_source_field_not_model_prediction_define_evidence(self):
        path=self.base/'labels.csv';path.write_text('match_id,steamid,isCheater,prediction\nm1,7.6e16,1,0\nm2,7.7e16,0,1\n')
        atomic_json(path.with_suffix('.csv.receipt.json'),dict(sha256=sha256(path),member='labels.csv',archive_url='https://example.test/source'))
        evidence=load_evidence([path]);self.assertEqual(set(evidence),{'m1'})
        self.assertFalse(evidence['m1'][0]['exact_player_identity_verified'])
        path.write_text(path.read_text()+'tampered')
        with self.assertRaises(ValueError):load_evidence([path])
        self.assertEqual(match_id('g151-b-20231219130312541456766_de_dust2.dem'),'g151-b-20231219130312541456766')

    def test_existing_renderer_entrypoint_is_used_and_stop_and_storage_guards_apply(self):
        config=settings()
        with patch('pnw.xguardian_pilot.generated_render_config',return_value=self.base/'render.json'):
            command=render_command(config,probe_seconds=10,prepare_only=True)
        self.assertIn(str(Path('scripts/Render-Demos.ps1').resolve()),command)
        self.assertIn('-InputPath',command);self.assertIn('-PrepareOnly',command);self.assertIn('-ProbeSeconds',command)
        root=self.base/'pilot';root.mkdir();(root/'file').write_bytes(b'x'*200)
        job=dict(client_root=str(self.base/'client'),pilot_control=dict(root=str(root),limit_bytes=250,headroom_bytes=100))
        with self.assertRaises(NeedsInput) as raised:check_pilot_control(job)
        self.assertEqual(raised.exception.status,'needs_storage_budget')
        (root/'STOP.request').touch()
        with self.assertRaises(NeedsInput) as raised:check_pilot_control(job)
        self.assertEqual(raised.exception.status,'stopped')

    def test_center_does_not_start_renderer_without_ready_sample(self):
        config=dict(root=str(self.base/'pilot'))
        with patch('pnw.xguardian_pilot.sample_state',return_value=dict(sample_ready=False)),patch('pnw.xguardian_pilot.subprocess.call') as child:
            result=run_center(config,action='render')
        self.assertEqual(result['stage'],'needs_sample');child.assert_not_called()

    def test_supervised_render_stop_terminates_only_owned_child_and_own_orphans(self):
        base=self.base/'render';base.mkdir()
        job=dict(base=str(base),pilot_control=dict(root=str(self.base)))
        stop=NeedsInput('stopped','Test stop')
        with patch('pnw.render_pipeline.check_pilot_control',side_effect=[None,stop]),patch('pnw.render_pipeline.subprocess.Popen') as child,patch('pnw.render_pipeline.stop_child_tree') as terminate,patch('pnw.render_pipeline.close_owned_orphans') as orphans:
            child.return_value.poll.return_value=None
            with self.assertRaises(NeedsInput):script(job,'render_full_demo_10pov.py')
            terminate.assert_called_once_with(child.return_value);orphans.assert_called_once_with(job)


if __name__=='__main__':unittest.main()
