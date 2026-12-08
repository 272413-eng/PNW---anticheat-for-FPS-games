import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import pandas as pd

from jsonschema import Draft202012Validator
from pnw.acquire import sha256
from pnw.core import normalize_label
from pnw.grant_report import record,clean_comparisons
from pnw import overnight
from pnw.render_jobs import ROOT, load_json
from pnw.render_specs import PROFILES


class GrantReportTests(unittest.TestCase):
    def test_clean_subset_preserves_four_profiles_and_rejects_partial_or_flagged_groups(self):
        rows=[dict(raw_sha256='source',player_id_pseudo=player,renderer_settings=dict(variant=variant,probe_seconds=20,software_qc=dict(ok=True)))
              for player in ('ok','flagged','missing') for variant in PROFILES]
        next(r for r in rows if r['player_id_pseudo']=='flagged')['renderer_settings']['software_qc']['ok']=False
        rows=[r for r in rows if not (r['player_id_pseudo']=='missing' and r['renderer_settings']['variant']=='1080p60')]
        clean=clean_comparisons(rows)
        self.assertEqual(len(clean),4)
        self.assertTrue(all(r['player_id_pseudo']=='ok' for r in clean))

    def test_positive_match_never_becomes_ten_positive_pov_labels_and_keeps_segment_map(self):
        job=dict(source_demo_sha256='a'*64, source_demo='demo.dem', base='test',
            header=dict(patch_version='13983',map_name='de_dust2'), probe_seconds=20,
            profile=dict(adapter='bridge',client_sha256='c'*64),version={})
        state=dict(output_fps=30,native_fps=32,resolution=[1280,720])
        player=dict(steamid='76561199509442796',validation=dict(decoded_frames=570),
            chunks=[dict(output_start_frame=0,output_end_frame_exclusive=570,start_tick=8000,end_tick=9280,
                         trim_leading_output_frames=30,retained_source_start_tick_estimate=8064)])
        source=dict(original_filename='match_de_dust2.dem',source_positive=True,
                    source_evidence=[dict(source_label='1',exact_player_identity_verified=False)])
        verified=dict(path='result.mp4',sha256='b'*64)
        with patch('pnw.grant_report.sha256',return_value='d'*64):
            row=record(job,state,player,source,verified)
            alternate=record(job,dict(state,output_fps=60,native_fps=64,resolution=[1920,1080]),player,source,verified)
        Draft202012Validator(load_json(ROOT/'configs/manifest.schema.json')).validate(row)
        self.assertEqual(row['label'],'unlabeled')
        self.assertEqual(row['label_scope'],None)
        self.assertEqual(row['evidence_type'],'none')
        self.assertEqual(normalize_label(row['original_annotation'])['label'],'unlabeled')
        self.assertEqual(row['start_tick'],None)  # Concatenated footage is not continuous demo time.
        segment=row['transformations'][-1]['source_segments'][0]
        self.assertEqual(segment['retained_source_start_tick_estimate'],8064)
        self.assertEqual(row['group_id'],alternate['group_id'])
        self.assertEqual(row['player_id_pseudo'],alternate['player_id_pseudo'])
        self.assertNotEqual(row['clip_id'],alternate['clip_id'])

    def test_resume_retains_original_measured_costs_without_launching_a_game(self):
        parent=ROOT/'data/testtmp';parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as td:
            root=Path(td).resolve();self.assertTrue(root.is_relative_to(parent.resolve()))
            client=root/'data/cs2-workers/team-proof/game/bin/win64';client.mkdir(parents=True)
            (client/'cs2.exe').write_bytes(b'fixture only')
            (root/'configs').mkdir();(root/'configs/cs2-historical-versions.json').write_text('[{"demo_patch_version":"13983"}]')
            demo=root/'source.dem';demo.write_bytes(b'test fixture, not a playable DEM')
            digest=sha256(demo)
            source=dict(source_path=str(demo),sha256=digest,source_positive=True)
            output=root/'outputs';output.mkdir();(output/'job.json').write_text('{}')
            collection=root/'collection';collection.mkdir()
            prior=[dict(task=digest[:12]+'-'+variant+'-'+kind,status='complete',output=str(output),
                        metrics=dict(wall_seconds=1234)) for kind in ('sample','full') for variant in PROFILES]
            (collection/'results.json').write_text(json.dumps(prior))
            with patch.object(overnight,'ROOT',root),patch.object(overnight,'create_plan',return_value=dict(workers=[dict(jobs=[source])])),patch('demoparser2.DemoParser') as parser,patch('pnw.render_pipeline.verify_outputs',return_value=dict(status='complete')),patch.object(overnight,'watch',side_effect=AssertionError('No render allowed for completed jobs')):
                parser.return_value.parse_event.return_value=pd.DataFrame(dict(tick=[1000]))
                final=overnight.run(collection,max_games=1,hours=0.1)
            self.assertEqual(final['completed_tasks'],8)
            self.assertTrue(all(r['metrics']['wall_seconds']==1234 for r in final['results']))


if __name__=='__main__':unittest.main()
