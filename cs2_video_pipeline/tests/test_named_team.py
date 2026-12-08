import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from pnw.acquire import atomic_json,sha256
from pnw.render_jobs import NeedsInput
from pnw.render_team import TEAM_NAMES,select_worker,worker_config,worker_report,distribute
from pnw.team_release import prepare_plan,build_release


class NamedTeamTests(unittest.TestCase):
    def test_name_is_required_and_cannot_select_another_persons_package(self):
        with tempfile.TemporaryDirectory() as directory:
            for worker_id,name in TEAM_NAMES.items():
                atomic_json(Path(directory)/'worker.json',dict(worker_id=worker_id,name=name))
                self.assertEqual(select_worker(directory,name.upper())['worker_id'],worker_id)
                for wrong in (None,'julia' if name!='julia' else 'kacper'):
                    with self.assertRaises(NeedsInput):select_worker(directory,wrong)

    def test_worker_paths_are_local_and_full_start_policy_is_distinct_from_probe(self):
        from pnw.render_jobs import ROOT
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'configs').mkdir()
            for filename in ('render-pipeline.json','cs2-historical-versions.json'):
                (root/'configs'/filename).write_bytes((ROOT/'configs'/filename).read_bytes())
            worker=dict(storage_budget_bytes=400_000_000_000)
            _,full=worker_config(root,worker,'1080p60',minimum_tick=5154)
            _,probe=worker_config(root,worker,'1080p60',probe=True,minimum_tick=5154)
            self.assertEqual(full['minimum_capture_tick'],5154)
            self.assertEqual(probe['minimum_capture_tick'],128)
            self.assertEqual(probe['probe_seconds'],10)
            self.assertEqual(full['seek_lead_ticks'],512)
            self.assertEqual(full['max_batch_raw_bytes'],24_000_000_000)
            self.assertTrue(Path(full['archive_root']).is_relative_to(root))
            versions=json.loads((root/'state/versions.json').read_text())
            self.assertTrue(all('installed_client_root' not in v for v in versions))

    def test_preflight_defers_eleven_player_demo_and_redistributes_without_losing_positive(self):
        import pandas as pd
        with tempfile.TemporaryDirectory() as directory:
            records=[]
            for number in range(8):
                source=Path(directory)/f'{number}.dem';source.write_bytes(str(number).encode())
                records.append(dict(sha256=sha256(source),source_path=str(source),bytes=source.stat().st_size,
                    original_filename=source.name,seconds=1200+number,source_positive=number==0))
            class Parser:
                def __init__(self,path):self.number=int(Path(path).stem)
                def parse_event(self,name):
                    if name!='round_announce_match_start':raise AssertionError(name)
                    return pd.DataFrame({'tick':[5000]})
                def parse_player_info(self):
                    count=11 if self.number==2 else 10
                    return pd.DataFrame({'steamid':range(1,count+1),'team_number':[2]*count})
            with patch('demoparser2.DemoParser',Parser):
                plan=prepare_plan(distribute(records))
            unique={j['sha256'] for w in plan['workers'] for j in w['jobs']}
            self.assertNotIn(records[2]['sha256'],unique)
            self.assertEqual(len(unique),7)
            self.assertEqual(plan['deferred'][0]['metadata_roster_unique'],11)
            self.assertTrue(any(j['source_positive'] for j in plan['workers'][0]['jobs']))
            self.assertTrue(all(j['full_capture_minimum_tick']==5064 for w in plan['workers'] for j in w['jobs']))

    def test_named_archives_contain_only_assigned_inputs_and_checked_inventory(self):
        from pnw.render_jobs import ROOT
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);records=[]
            for number in range(8):
                source=root/f'{number}.dem';source.write_bytes(f'demo-{number}'.encode())
                records.append(dict(sha256=sha256(source),source_path=str(source),bytes=source.stat().st_size,
                    original_filename=source.name,seconds=1200+number,source_positive=number==0))
            plan=distribute(records)
            for w in plan['workers']:
                w['name']=TEAM_NAMES[w['worker_id']];w['expected_full_mp4_files']=10*len(w['jobs'])
            with patch('pnw.team_release.package_sources',return_value=[('Start-Worker.ps1',ROOT/'scripts/Start-Worker.ps1')]):
                packages=build_release(plan,root/'release')
            for entry,worker in zip(packages,plan['workers']):
                with zipfile.ZipFile(root/'release'/entry['file']) as archive:
                    assigned=json.loads(archive.read('worker.json'))
                    self.assertEqual(assigned['name'],entry['name'])
                    self.assertTrue(all('source_path' not in j for j in assigned['jobs']))
                    demos={n.split('/')[1] for n in archive.namelist() if n.endswith('.dem')}
                    self.assertEqual(demos,{j['sha256'] for j in worker['jobs']})
                    for record in json.loads(archive.read('PACKAGE-CONTENTS.json'))['files']:
                        data=archive.read(record['path'])
                        self.assertEqual(len(data),record['bytes'])
                        self.assertEqual(hashlib.sha256(data).hexdigest(),record['sha256'])
                    self.assertIsNone(archive.testzip())

    def test_report_excludes_probe_and_incomplete_jobs_and_exports_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'state').mkdir();base=root/'outputs/match';base.mkdir(parents=True)
            video=base/'01_player.mp4';video.write_bytes(b'example')
            atomic_json(base/'job.json',dict(output_fps=30,width=1280,height=720))
            atomic_json(root/'state/task-good.json',dict(status='complete_with_review',job_id='good',variant='720p30',output=str(base)))
            atomic_json(root/'state/task-probe.json',dict(status='complete',probe=True,job_id='probe'))
            atomic_json(root/'state/task-pending.json',dict(status='running',job_id='pending'))
            verified=dict(status='complete_with_review',files=[dict(path=str(video),player=1,steamid='76561190000000000',sha256=sha256(video),seconds=20)])
            worker=dict(worker_id='person02',name='kacper',jobs=[dict(job_id='good',sha256='a'*64,source_positive=False),dict(job_id='pending')])
            with patch('pnw.render_pipeline.verify_outputs',return_value=verified) as check:
                report=worker_report(root,worker)
            self.assertEqual(report['videos'],1);self.assertEqual(report['completed_tasks'],1)
            check.assert_called_once()
            row=json.loads((root/'team-manifest.jsonl').read_text())
            self.assertEqual(row['video_path'],'outputs/match/01_player.mp4')
            self.assertEqual(row['label'],'unlabeled')
            self.assertEqual(row['verification_status'],'complete_with_review')


if __name__=='__main__':unittest.main()
