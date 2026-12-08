import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import threading
import unittest
import zipfile
import zstandard
from pnw.xguardian_bounded import run,DiskBudget,DiskLimitReached,directory_bytes,validate_config
from tests.test_xguardian_collection import demo,command


class BoundedTests(unittest.TestCase):
    def setUp(self):
        parent=Path(__file__).resolve().parents[1]/'data/testtmp';parent.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='bounded-',dir=parent);self.base=Path(self.temp.name).resolve()
        self.assertTrue(self.base.is_relative_to(parent.resolve()))
        self.originals=[demo(p).replace(command(7,1,b'payload'),command(7,1,os.urandom(300000))) for p in [13976,13978,13983]]
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode='w') as tar:
            for i,data in enumerate(self.originals):
                if i==2:name='direct.dem';content=data
                else:
                    zbuf=io.BytesIO()
                    with zipfile.ZipFile(zbuf,'w',zipfile.ZIP_STORED) as z:z.writestr(f'game{i}.dem',data)
                    name=f'original/game{i}.zip';content=zbuf.getvalue()
                info=tarfile.TarInfo(name);info.size=len(content);tar.addfile(info,io.BytesIO(content))
        compressed=zstandard.ZstdCompressor().compress(buf.getvalue());mid=len(compressed)//2
        self.bodies={'part1':compressed[:mid],'part2':compressed[mid:]};self.requests=[];self.ignore_range=False
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                body=owner.bodies[self.path[1:]];lo,hi=map(int,self.headers['Range'][6:].split('-'));owner.requests.append((self.path,lo,hi))
                self.send_response(200 if owner.ignore_range else 206)
                self.send_header('Content-Range',f'bytes {lo}-{hi}/{len(body)}');self.end_headers()
                try:self.wfile.write(body if owner.ignore_range else body[lo:hi+1])
                except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        root=self.base/'output'
        parts=[]
        for i,(name,body) in enumerate(self.bodies.items(),1):
            parts.append(dict(part=i,path=str(root/'archives'/name),size=len(body),checksum='md5:'+hashlib.md5(body).hexdigest(),
                name=name,record_id=name,url=f'http://127.0.0.1:{self.server.server_port}/{name}'))
        self.config=dict(root=str(root),parts=parts,disk_limit_bytes=8_000_000,control_headroom_bytes=2_000_000,
            reserve_bytes=0,download_chunk_bytes=16384,existing_range_cache=str(self.base/'cache'),
            max_zstd_window_bytes=2**21,max_nested_zip_bytes=1_000_000,max_demo_bytes=1_000_000,max_zip_entries=100)

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()

    def test_download_sort_checksums_direct_member_and_idempotent_resume(self):
        result=run(self.config);self.assertEqual(result['status'],'complete')
        root=Path(self.config['root'])
        self.assertEqual(sorted(p.read_bytes() for p in (root/'demos').rglob('*.dem')),sorted(self.originals))
        self.assertEqual(len(list((root/'demos/CS2').iterdir())),3)
        self.assertEqual(result['complete_source_parts'],2)
        self.assertEqual(result['new_transfer_bytes_this_run'],sum(len(b) for b in self.bodies.values()))
        before=len(self.requests);again=run(self.config)
        self.assertEqual(again['status'],'complete');self.assertEqual(before,len(self.requests))
        self.assertEqual(again['new_transfer_bytes_this_run'],0)
        self.assertEqual(len((root/'manifest.jsonl').read_text().splitlines()),3)

    def test_disk_cap_counts_archives_temporary_demos_and_existing_files_then_resumes(self):
        root=Path(self.config['root']);root.mkdir();(root/'preexisting.bin').write_bytes(b'x'*70000)
        self.config['disk_limit_bytes']=3_000_000
        result=run(self.config)
        self.assertEqual(result['status'],'disk_limit_reached')
        self.assertLessEqual(directory_bytes(root),self.config['disk_limit_bytes'])
        self.assertGreater(len(self.requests),0)
        first_downloaded=result['new_transfer_bytes_this_run'];self.assertGreater(first_downloaded,0)
        self.config['disk_limit_bytes']=8_000_000
        resumed=run(self.config)
        self.assertEqual(resumed['status'],'complete')
        self.assertEqual(first_downloaded+resumed['new_transfer_bytes_this_run'],sum(len(b) for b in self.bodies.values()))
        self.assertEqual(sorted(p.read_bytes() for p in (root/'demos').rglob('*.dem')),sorted(self.originals))
        self.assertEqual((root/'preexisting.bin').stat().st_size,70000)

    def test_no_transfer_when_zero_limit_and_stop_requires_explicit_resume(self):
        result=run(self.config,max_transfer=0)
        self.assertEqual(result['status'],'transfer_limit_reached');self.assertEqual(self.requests,[])
        root=Path(self.config['root']);(root/'STOP.request').touch()
        with self.assertRaises(RuntimeError):run(self.config)
        result=run(self.config,max_transfer=0,resume=True)
        self.assertEqual(result['status'],'transfer_limit_reached');self.assertFalse((root/'STOP.request').exists())

    def test_server_ignoring_range_is_rejected_without_bulk_download(self):
        self.ignore_range=True
        result=run(self.config)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['new_transfer_bytes_this_run'],0)
        self.assertEqual(len(self.requests),1)
        self.assertEqual(result['compressed_bytes_on_disk'],0)

    def test_publisher_checksum_mismatch_is_not_marked_complete(self):
        self.config['parts'][0]['checksum']='md5:'+'0'*32
        with self.assertLogs(level='ERROR'):
            result=run(self.config)
        self.assertEqual(result['status'],'failed')
        self.assertIn('Publisher MD5 mismatch',result['error'])
        self.assertEqual(result['complete_source_parts'],0)

    def test_reservation_includes_future_spool_and_other_paths_are_rejected(self):
        root=Path(self.config['root']);root.mkdir()
        budget=DiskBudget(root,1000,control_headroom=100,free_reserve=0)
        with budget.reserve(500) as token:
            with self.assertRaises(DiskLimitReached):budget.check(401)
            (root/'spool').write_bytes(b'x'*200);token.consume(200)
            with self.assertRaises(DiskLimitReached):budget.check(401)
        self.assertEqual(budget.reserved,0)
        budget.check(700)
        bad=dict(self.config,parts=[dict(self.config['parts'][0],path=str(self.base/'outside'))])
        with self.assertRaises(ValueError):validate_config(bad)


if __name__=='__main__':unittest.main()
