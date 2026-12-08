import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from pnw.render_jobs import ROOT


@unittest.skipUnless(os.name=='nt','PowerShell starter is Windows-only')
class WorkerStarterTests(unittest.TestCase):
    def test_start_orders_interactive_preparation_before_background_run_and_rejects_wrong_name(self):
        parent=(ROOT/'data/testtmp').resolve();parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            root=Path(directory).resolve();self.assertTrue(root.is_relative_to(parent))
            (root/'scripts').mkdir()
            shutil.copyfile(ROOT/'scripts/Start-Worker.ps1',root/'Start-Worker.ps1')
            assignment=b'{"worker_id":"person02","name":"kacper"}'
            (root/'worker.json').write_bytes(assignment)
            (root/'PACKAGE-CONTENTS.json').write_text(json.dumps({'files':[dict(path='worker.json',bytes=len(assignment),sha256=hashlib.sha256(assignment).hexdigest())]}))
            # No Steam, installation or game process: record the orchestration only.
            (root/'scripts/Render-Team.ps1').write_text('''param([string]$Action,[string]$Name,[string]$SteamUser,[switch]$Background)
@{action=$Action;name=$Name;login=$SteamUser;background=[bool]$Background} | ConvertTo-Json -Compress | Add-Content -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) 'steps.jsonl')
exit 0
''',encoding='utf-8')
            command=['powershell.exe','-NoProfile','-File',str(root/'Start-Worker.ps1')]
            wrong=subprocess.run(command+['-Name','julia'],capture_output=True,text=True)
            self.assertNotEqual(wrong.returncode,0)
            self.assertFalse((root/'steps.jsonl').exists())
            correct=subprocess.run(command+['-Name','kacper','-SteamUser','test-login'],capture_output=True,text=True)
            self.assertEqual(correct.returncode,0,correct.stderr)
            rows=[json.loads(line) for line in (root/'steps.jsonl').read_text(encoding='utf-8-sig').splitlines()]
            self.assertEqual([r['action'] for r in rows],['Initialize','Calibrate','Run'])
            self.assertEqual([r['background'] for r in rows],[False,False,True])
            self.assertEqual(rows[0]['login'],'test-login')
            self.assertTrue(all(r['name']=='kacper' for r in rows))
            self.assertTrue(all(not r['login'] for r in rows[1:]))


if __name__=='__main__':unittest.main()
