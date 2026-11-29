"""Read single members from a huge remote ZIP (Zenodo) using HTTP Range requests.

    python remote_zip.py list  [--grep PATTERN]
    python remote_zip.py get   MEMBER_PATH [MEMBER_PATH ...] --out DIR

Only the central directory + requested members are downloaded,
so we don't have to fetch the whole 22 GB XGuardian artifact.
"""
import argparse
import io
import os
import re
import sys
import time
import urllib.request
import zipfile

URL = "https://zenodo.org/api/records/17845614/files/XGuardian_USENIX_Sec_26.zip/content"


class HttpRangeFile(io.RawIOBase):
    """Seekable read-only file over HTTP Range with a simple block cache."""

    def __init__(self, url, block=4 * 1024 * 1024):
        self.url = url
        self.block = block
        self.pos = 0
        self.cache = {}
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Length"])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        if whence == 0:
            self.pos = off
        elif whence == 1:
            self.pos += off
        else:
            self.pos = self.size + off
        return self.pos

    def _fetch(self, start, end):
        for attempt in range(6):
            try:
                req = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{end}"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    return r.read()
            except Exception as e:  # noqa: BLE001
                wait = 2 ** attempt
                print(f"  range {start}-{end} failed ({e}); retry in {wait}s", file=sys.stderr)
                time.sleep(wait)
        raise RuntimeError("too many failures")

    def _block(self, idx):
        if idx not in self.cache:
            if len(self.cache) > 16:
                self.cache.pop(next(iter(self.cache)))
            s = idx * self.block
            e = min(s + self.block, self.size) - 1
            self.cache[idx] = self._fetch(s, e)
        return self.cache[idx]

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        n = min(n, self.size - self.pos)
        out = bytearray()
        while n > 0:
            idx, off = divmod(self.pos, self.block)
            chunk = self._block(idx)[off:off + n]
            if not chunk:
                break
            out += chunk
            self.pos += len(chunk)
            n -= len(chunk)
        return bytes(out)

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def open_zip():
    f = HttpRangeFile(URL)
    return zipfile.ZipFile(io.BufferedReader(f, buffer_size=1 << 20))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("list")
    lp.add_argument("--grep", default=None)
    gp = sub.add_parser("get")
    gp.add_argument("members", nargs="+")
    gp.add_argument("--out", required=True)
    a = ap.parse_args()

    z = open_zip()
    if a.cmd == "list":
        pat = re.compile(a.grep) if a.grep else None
        for i in z.infolist():
            if pat is None or pat.search(i.filename):
                print(f"{i.file_size/1e6:12.2f} MB  {i.filename}")
        return

    os.makedirs(a.out, exist_ok=True)
    for m in a.members:
        info = z.getinfo(m)
        # flatten path -> keep only basename-safe relative path inside out dir
        rel = m.replace("\\", "/").split("XGuardian/XGuardian/")[-1].lstrip("/")
        rel = os.path.normpath(rel)
        if rel.startswith("..") or os.path.isabs(rel):
            raise ValueError(f"unsafe member path: {m}")
        dst = os.path.join(a.out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        print(f"-> {m} ({info.file_size/1e6:.1f} MB) => {dst}", flush=True)
        with z.open(info) as src, open(dst, "wb") as out:
            while True:
                buf = src.read(8 << 20)
                if not buf:
                    break
                out.write(buf)


if __name__ == "__main__":
    main()
