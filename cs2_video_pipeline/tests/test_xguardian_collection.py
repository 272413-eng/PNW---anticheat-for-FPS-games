import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile
import zstandard
from pnw.demo_header import read_header,version_folder
from pnw.xguardian_collection import run,store_demo,database,safe_target,download_asset,scan_raw


def v(n):
    result=bytearray()
    while n>=128:result.append((n&127)|128);n>>=7
    result.append(n);return bytes(result)


def command(cmd,tick,data=b''):return v(cmd)+v(tick)+v(len(data))+data


def demo(patch):
    header=b'\x0a\x08PBDEMS2\x00\x10'+v(patch)+b'\x2a\x09de_dust2'
    # Correctly length-prefix the map string in this format fixture.
    header=b'\x0a\x08PBDEMS2\x00\x10'+v(patch)+b'\x2a'+v(len(b'de_dust2'))+b'de_dust2'
    info=b'\x0d'+struct.pack('<f',1)+b'\x10'+v(64)+b'\x18'+v(64)
    return b'PBDEMS2\x00'+b'\0'*8+command(1,0,header)+command(7,1,b'payload')+command(0,64)+command(2,64,info)


class CollectionTests(unittest.TestCase):
    def test_damaged_nested_zip_is_reported_and_following_demo_is_processed(self):
        buf=io.BytesIO();original=demo(13978)
        zbuf=io.BytesIO()
        with zipfile.ZipFile(zbuf,'w') as z:z.writestr('good.dem',original)
        with tarfile.open(fileobj=buf,mode='w') as tar:
            for name,content in [('broken.zip',zbuf.getvalue()[:40]),('good.zip',zbuf.getvalue())]:
                info=tarfile.TarInfo(name);info.size=len(content);tar.addfile(info,io.BytesIO(content))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'work').mkdir()
            source=root/'part';source.write_bytes(zstandard.ZstdCompressor().compress(buf.getvalue()))
            c=dict(root=td,parts=[dict(path=str(source),size=source.stat().st_size,record_id='fixture')],
                reserve_bytes=0,max_zstd_window_bytes=2**20,max_nested_zip_bytes=10000,max_demo_bytes=10000,max_zip_entries=100)
            scan_raw(c,threading.Event())
            result=json.loads((root/'versions.json').read_text())
            self.assertTrue(result['scan_complete']);self.assertEqual(result['unexamined_containers'],1)
            self.assertEqual(result['unique_demo_files'],1)
            errors=json.loads((root/'container-errors.json').read_text())['errors']
            self.assertEqual(errors[0]['tar_member'],'broken.zip')
            self.assertEqual(Path(errors[0]['detail']['preserved_path']).read_bytes(),zbuf.getvalue()[:40])
            self.assertEqual(next((root/'demos').rglob('*.dem')).read_bytes(),original)

    def test_header_patch_and_preserve_unknown_original(self):
        data=demo(13983);header,prefix=read_header(io.BytesIO(data))
        self.assertEqual(header['patch_version'],'13983')
        self.assertEqual(header['map_name'],'de_dust2')
        self.assertTrue(version_folder(header).endswith('cs2_1.39.8.3__patch_13983'))
        self.assertTrue(data.startswith(prefix))
        with tempfile.TemporaryDirectory() as td:
            db=database(td);bad=b'not-a-demo-file-but-preserve-it-completely'
            store_demo(td,db,'bad-source',io.BytesIO(bad),len(bad),dict(demo_member='bad.dem'),0)
            row=json.loads(db.execute('SELECT record FROM demos').fetchone()[0]);db.close()
            self.assertEqual(Path(row['demo_path']).read_bytes(),bad)
            self.assertIsNone(row['patch_version'])
            with self.assertRaises(ValueError):safe_target(td,'../escape')

    def test_full_download_multipart_scan_repository_and_resume(self):
        originals=[demo(13976),demo(13983)]
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode='w') as tar:
            for i,data in enumerate(originals):
                zbuf=io.BytesIO()
                with zipfile.ZipFile(zbuf,'w',zipfile.ZIP_DEFLATED) as z:z.writestr(f'match{i}.dem',data)
                content=zbuf.getvalue();info=tarfile.TarInfo(f'original/match{i}.zip');info.size=len(content);tar.addfile(info,io.BytesIO(content))
        compressed=zstandard.ZstdCompressor().compress(buf.getvalue());mid=len(compressed)//2
        zbuf=io.BytesIO()
        with zipfile.ZipFile(zbuf,'w') as z:z.writestr('home2/data1/J.Zhang/XGuardian/XGuardian/README.md',b'Fixture code, never executed')
        assets={'artifact':zbuf.getvalue(),'part1':compressed[:mid],'part2':compressed[mid:]};requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                body=assets[self.path[1:]];lo,hi=map(int,self.headers['Range'][6:].split('-'));requests.append(self.path)
                self.send_response(206);self.send_header('Content-Range',f'bytes {lo}-{hi}/{len(body)}');self.end_headers();self.wfile.write(body[lo:hi+1])
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                def asset(name):
                    body=assets[name]
                    return dict(path=str(Path(td)/'archives'/name),size=len(body),checksum='md5:'+hashlib.md5(body).hexdigest(),record_id=name,url=f'http://127.0.0.1:{server.server_port}/{name}')
                c=dict(root=str(Path(td)/'collection'),artifact=asset('artifact'),parts=[asset('part1'),asset('part2')],
                    reserve_bytes=0,archive_reserve_bytes=0,max_zstd_window_bytes=2**20,max_nested_zip_bytes=100000,max_demo_bytes=100000,
                    max_zip_entries=100,max_artifact_expanded_bytes=100000,download_workers=2,download_chunk_bytes=1000)
                with patch('pnw.xguardian_collection.seed_pilot'),patch('pnw.xguardian_collection.seed_cached_prefix'):run(c)
                result=json.loads((Path(c['root'])/'versions.json').read_text())
                self.assertTrue(result['scan_complete']);self.assertEqual(result['unique_demo_files'],2)
                grouped=list((Path(c['root'])/'demos').rglob('*.dem'))
                self.assertEqual(sorted(p.read_bytes() for p in grouped),sorted(originals))
                self.assertEqual((Path(c['root'])/'repository/README.md').read_bytes(),b'Fixture code, never executed')
                self.assertEqual(json.loads((Path(c['root'])/'job.json').read_text())['status'],'complete')
                before=len(requests)
                for a in [c['artifact']]+c['parts']:download_asset(a,threading.Event(),0,1000)
                self.assertEqual(before,len(requests))
        finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
