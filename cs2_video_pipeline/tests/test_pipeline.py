import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
import subprocess
import sys
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pnw.acquire import download, plan
from pnw.core import normalize_label, ticks, assign_groups, validate_annotation_target


class ContractTests(unittest.TestCase):
    def test_ban_is_not_clip_cheating(self):
        a = dict(label='cheating', scope='account', evidence_type='platform_ban', evidence_ref='platform:123')
        r = normalize_label(a)
        self.assertEqual(r['label'], 'uncertain')
        self.assertEqual(r['cheat_types'], [])
        self.assertEqual(r['original_annotation'], a)

    def test_missing_and_unsubstantiated_labels(self):
        self.assertEqual(normalize_label()['label'], 'unlabeled')
        with self.assertRaises(ValueError):
            normalize_label({'label':'legit'})
        with self.assertRaises(ValueError):
            normalize_label({'label':'banned'})

    def test_scoped_source_label_keeps_unverified_status(self):
        r = normalize_label(dict(label='cheating', scope='player_match', evidence_type='source_annotation', evidence_ref='labels.csv#42',cheat_types=['aim_assist']))
        self.assertEqual(r['verification_status'], 'imported_unverified')
        self.assertEqual(r['label_scope'], 'player_match')

    def test_annotation_cannot_label_other_player_or_interval(self):
        item = dict(player_id='A',match_id='M',start_seconds=5,end_seconds=10,
            annotation=dict(label='cheating',scope='interval',player_id='B',match_id='M',start_seconds=0,end_seconds=20))
        with self.assertRaises(ValueError): validate_annotation_target(item)
        item['annotation']['player_id']='A';item['annotation']['end_seconds']=9
        with self.assertRaises(ValueError): validate_annotation_target(item)
        item['annotation']['end_seconds']=10
        validate_annotation_target(item)

    def test_half_open_time(self):
        self.assertEqual(ticks(2, 4, 100, 64), (228,356))
        self.assertEqual(ticks(0, 1, None, None), (None,None))
        for args in [(2,1,0,64),(0,1,0,0),(0,.01,0,64)]:
            with self.assertRaises(ValueError): ticks(*args)

    def test_transitive_grouping_and_cross_source_player(self):
        def row(i,m,p,source='s'):
            return dict(clip_id=str(i),source=source,match_id=m,session_id=None,player_id_pseudo=p,
                player_identity_scope='global',raw_sha256=str(i),video_sha256=str(i))
        rows = assign_groups([row(1,'M1','A'),row(2,'M1','B'),row(3,'M2','B'),row(4,'M3','B','other'),row(5,'M4','C')])
        self.assertEqual(len({r['group_id'] for r in rows[:4]}),1)
        self.assertNotEqual(rows[0]['group_id'],rows[4]['group_id'])
        shuffled=assign_groups(list(reversed([dict(r) for r in rows])))
        self.assertEqual({r['clip_id']:r['group_id'] for r in rows},{r['clip_id']:r['group_id'] for r in shuffled})

    def test_budget_is_aggregate(self):
        with self.assertRaises(ValueError):plan([{'size':60},{'size':60}],100,10)

    def test_zip_extraction_blocks_escape_and_expansion(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for name,member,limit,success in [('safe','ok.txt',100,True),('escape','../escaped.txt',100,False),('large','large.txt',5,False)]:
                archive=root/(name+'.zip')
                with zipfile.ZipFile(archive,'w') as z:z.writestr(member,b'1234567890')
                result=subprocess.run([sys.executable,'-m','pnw','extract','--input',str(archive),
                    '--output',str(root/name),'--max-bytes',str(limit)],capture_output=True)
                self.assertEqual(result.returncode==0,success,result.stderr)
            self.assertFalse((root/'escaped.txt').exists())
            self.assertEqual((root/'safe/ok.txt').read_bytes(),b'1234567890')


class DownloadTests(unittest.TestCase):
    def test_resume_and_idempotence_and_ignored_range(self):
        body = b'realistic download bytes' * 100
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                offset=int(self.headers.get('Range','bytes=0-')[6:-1])
                requests.append(offset)
                if self.path=='/ignore': offset=0
                self.send_response(206 if offset else 200)
                if offset:self.send_header('Content-Range',f'bytes {offset}-{len(body)-1}/{len(body)}')
                self.end_headers();self.wfile.write(body[offset:])
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                for route in ['resume','ignore']:
                    path=Path(td)/route
                    path.with_suffix('.part').write_bytes(body[:17])
                    asset=dict(path=str(path),size=len(body),sha256=hashlib.sha256(body).hexdigest(),url=f'http://127.0.0.1:{server.server_port}/{route}')
                    download(asset,len(body),retries=1)
                    self.assertEqual(path.read_bytes(),body)
                    before=len(requests);download(asset,len(body),retries=1)
                    self.assertEqual(len(requests),before)
                self.assertEqual(requests,[17,17])
        finally:
            server.shutdown();server.server_close();thread.join()


if __name__ == '__main__':unittest.main()
