import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import zipfile
from pnw.acquire import atomic_json,sha256
from pnw.remotezip import RangeReader,selected_extract
from pnw.xguardian_labels import import_labels,map_flag


class RemoteZipTests(unittest.TestCase):
    def test_exact_ranges_cache_budgets_and_selection(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('safe/labels.csv','isCheater\n1\n0\n')
            z.writestr('../escape.txt','no')
        body=buf.getvalue();requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                start,end=map(int,self.headers['Range'][6:].split('-'));requests.append((start,end))
                if self.path=='/ignore':
                    self.send_response(200);self.end_headers();self.wfile.write(body);return
                self.send_response(206);self.send_header('Content-Range',f'bytes {start}-{end}/{len(body)}')
                self.end_headers();self.wfile.write(body[start:end+1])
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                url=f'http://127.0.0.1:{server.server_port}/zip';cache=Path(td)/'cache'
                reader=RangeReader(url,len(body),10_000,cache)
                records=selected_extract(reader,['safe/labels.csv'],Path(td)/'out')
                self.assertEqual(records[0]['sha256'],hashlib.sha256(b'isCheater\n1\n0\n').hexdigest())
                self.assertLess(reader.transferred,len(body)*3)
                before=len(requests)
                reader2=RangeReader(url,len(body),0,cache)
                selected_extract(reader2,['safe/labels.csv'],Path(td)/'out2')
                self.assertEqual(len(requests),before)
                with self.assertRaises(ValueError):selected_extract(reader2,['../escape.txt'],Path(td)/'out3')
                with self.assertRaises(ValueError):selected_extract(reader2,['safe/labels.csv'],Path(td)/'out4',max_bytes=1)
                with self.assertRaises(ValueError):RangeReader(url,len(body),1,Path(td)/'new').read(2)
                with patch('pnw.remotezip.time.sleep'),self.assertRaisesRegex(ValueError,'exact HTTP Range'):
                    RangeReader(url.replace('/zip','/ignore'),len(body),1000,cache).read(4)
        finally:
            server.shutdown();server.server_close();thread.join()


class LabelImportTests(unittest.TestCase):
    def test_source_flag_not_prediction_and_lossy_id_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'test.csv';output=Path(td)/'out.jsonl'
            path.write_text('steamid,match_id,isCheater,original_prediction_avg\n7.656119880599549e+16,M,1,0.01\n7.656119797245512e+16,M,0,0.99\n')
            atomic_json(path.with_suffix('.csv.receipt.json'),dict(sha256=sha256(path),archive_url='https://zenodo.org/example',member='test.csv'))
            with patch('pnw.xguardian_labels.atomic_json'):
                report=import_labels(path,output)
            rows=[json.loads(x) for x in output.read_text().splitlines()]
            self.assertEqual([r['label'] for r in rows],['cheating','uncertain'])
            self.assertEqual(rows[0]['source_player_ref'],'7.656119880599549e+16')
            self.assertIsNone(rows[0]['video_path'])
            self.assertEqual(rows[0]['verification_status'],'imported_unverified')
            self.assertEqual(rows[0]['cheat_types'],['unknown'])
            self.assertEqual(report['records'],2)
            path.write_text('tampered')
            with self.assertRaisesRegex(ValueError,'receipt'):import_labels(path,output)
        with self.assertRaises(ValueError):map_flag('True')


if __name__=='__main__':unittest.main()
