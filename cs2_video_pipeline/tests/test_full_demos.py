import io
import struct
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zstandard
from pnw.demo_framing import inspect_demo
from pnw.full_demos import acquire,safe_member


def v(n):
    out=bytearray()
    while n>=128:out.append((n&127)|128);n>>=7
    out.append(n);return bytes(out)


def command(cmd,tick,payload=b''):return v(cmd)+v(tick)+v(len(payload))+payload


def fixture(index=0):
    info=b'\x0d'+struct.pack('<f',1.0)+b'\x10'+v(64)+b'\x18'+v(64)
    return b'PBDEMS2\x00'+b'\x00'*8+command(1,0)+command(7,1,bytes([index]))+command(0,64)+command(2,64,info)


class FramingTests(unittest.TestCase):
    def test_terminal_info_and_rejection_of_truncation(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.dem';p.write_bytes(fixture())
            result=inspect_demo(p)
            self.assertTrue(result['recording_complete'])
            self.assertEqual(result['file_info']['playback_seconds'],1)
            p.write_bytes(fixture()[:-1])
            with self.assertRaisesRegex(ValueError,'Truncated'):inspect_demo(p)
            p.write_bytes(b'PBDEMS2\x00'+b'\x00'*8+command(1,0)+command(7,64))
            with self.assertRaisesRegex(ValueError,'Stop'):inspect_demo(p)

    def test_stream_extracts_exactly_four_entire_members(self):
        tar_bytes=io.BytesIO()
        originals={}
        with tarfile.open(fileobj=tar_bytes,mode='w') as tar:
            for i in range(5):
                original=fixture(i);originals[f'match{i}.dem']=original
                zip_bytes=io.BytesIO()
                with zipfile.ZipFile(zip_bytes,'w',zipfile.ZIP_DEFLATED) as z:z.writestr(f'match{i}.dem',original)
                data=zip_bytes.getvalue();member=tarfile.TarInfo(f'raw/match{i}.zip');member.size=len(data)
                tar.addfile(member,io.BytesIO(data))
        compressed=zstandard.ZstdCompressor().compress(tar_bytes.getvalue())
        class MemoryRange(io.BytesIO):
            def __init__(self):super().__init__(compressed);self.size=len(compressed);self.transferred=0;self.requests=[]
            def read(self,n=-1):
                b=super().read(n);self.transferred+=len(b);return b
        with tempfile.TemporaryDirectory() as td:
            config=dict(output=td,url='fixture://unit-test-only',part_size=len(compressed),max_transfer_bytes=10000,
                chunk_bytes=512,max_zstd_window_bytes=1024*1024, max_tar_members=10,
                max_tar_expanded_bytes=100000,max_zip_bytes=10000,max_zip_members=5,max_demo_bytes=10000,
                count=4,publisher_part_checksum='not-a-real-source')
            with patch('pnw.full_demos.RangeReader',return_value=MemoryRange()):rows=acquire(config)
            self.assertEqual(len(rows),4)
            self.assertEqual(len(list(Path(td).rglob('*.dem'))),4)
            for row in rows:
                data=Path(row['demo_path']).read_bytes()
                self.assertEqual(data,originals[row['demo_member']])
                self.assertTrue(inspect_demo(row['demo_path'])['recording_complete'])
                self.assertEqual(row['label'],'unlabeled')
            with patch('pnw.full_demos.RangeReader',side_effect=AssertionError('Network must not be accessed')):
                cached=acquire(config)
            self.assertEqual(cached,rows)

    def test_member_paths(self):
        for unsafe in ['../x.dem','/tmp/x.dem','C:/x.dem','bad\\x.dem']:
            with self.assertRaises(ValueError):safe_member(unsafe)


if __name__=='__main__':unittest.main()
