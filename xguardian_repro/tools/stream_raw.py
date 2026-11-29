"""Stream the raw XGuardian demo archive (XGuardian_raw.tar.zst.part.001..013, ~585 GB) from Zenodo
without storing it: HTTP -> zstd -> tar (stream mode). Lets us list members or pull selected demos.

    python tools/stream_raw.py list --max-members 30
    python tools/stream_raw.py extract --want want.txt --out D:/xg_raw --max-gb 48

The parts are consecutive byte ranges of ONE .tar.zst, so the stream must start at part 001;
we continue seamlessly into the next part when one ends.
"""
import argparse
import os
import re
import sys
import tarfile
import time
import urllib.request

import zstandard

PART_RECORDS = ["17838584", "17838763", "17838827", "17838865", "17839153", "17844922", "17844928",
                "17844938", "17844942", "17844950", "17844964", "17844969", "17844977"]


def part_url(i):
    return (f"https://zenodo.org/api/records/{PART_RECORDS[i]}/files/"
            f"XGuardian_raw.tar.zst.part.{i + 1:03d}/content")


class MultiPartStream:
    """Read-only stream over the concatenated parts, with reconnect on failure."""

    def __init__(self, first_part=0, last_part=12):
        self.part = first_part
        self.last = last_part
        self.pos = 0          # offset inside current part
        self.total = 0
        self.resp = None
        self.t0 = time.time()

    def _open(self):
        req = urllib.request.Request(part_url(self.part), headers={"Range": f"bytes={self.pos}-"})
        self.resp = urllib.request.urlopen(req, timeout=120)

    def read(self, n=-1):
        n = 1 << 20 if n is None or n < 0 else n
        for attempt in range(20):
            try:
                if self.resp is None:
                    self._open()
                b = self.resp.read(n)
                if b:
                    self.pos += len(b)
                    self.total += len(b)
                    return b
                # end of this part
                self.resp.close()
                self.resp = None
                if self.part >= self.last:
                    return b""
                self.part += 1
                self.pos = 0
            except Exception as e:  # noqa: BLE001
                print(f"  stream error ({e}); reconnect {attempt}", file=sys.stderr, flush=True)
                self.resp = None
                time.sleep(min(60, 2 ** attempt))
        raise RuntimeError("stream failed")

    def rate(self):
        return self.total / max(time.time() - self.t0, 1e-6) / 1e6


def iter_members(stream):
    dctx = zstandard.ZstdDecompressor(max_window_size=2 ** 31)
    reader = dctx.stream_reader(stream, read_size=1 << 20)
    tf = tarfile.open(fileobj=reader, mode="r|")
    try:
        for m in tf:
            yield tf, m
    except (tarfile.ReadError, EOFError, zstandard.ZstdError) as e:   # stream cut at a part boundary
        print(f"stream ended: {e}", file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("list")
    lp.add_argument("--max-members", type=int, default=50)
    ep = sub.add_parser("extract")
    ep.add_argument("--want", required=True, help="file with one match id per line")
    ep.add_argument("--out", required=True)
    ep.add_argument("--max-gb", type=float, default=1e9, help="stop after this many compressed GB")
    ep.add_argument("--last-part", type=int, default=13)
    a = ap.parse_args()

    stream = MultiPartStream(0, (a.last_part - 1) if a.cmd == "extract" else 12)
    if a.cmd == "list":
        for i, (tf, m) in enumerate(iter_members(stream)):
            print(f"{m.size / 1e6:10.1f} MB  {m.name}", flush=True)
            if i + 1 >= a.max_members:
                break
        print(f"streamed {stream.total / 1e6:.0f} MB at {stream.rate():.1f} MB/s")
        return

    want = {l.strip() for l in open(a.want) if l.strip()}
    os.makedirs(a.out, exist_ok=True)
    got = 0
    for tf, m in iter_members(stream):
        if not m.isfile():
            continue
        base = os.path.basename(m.name)
        mm = re.match(r"^(g\d+-(?:[a-z]-)?\d+)_", base)
        mid = mm.group(1) if mm else None
        if mid in want and re.fullmatch(r"[A-Za-z0-9_.-]+", base):
            dst = os.path.join(a.out, base)
            if not os.path.exists(dst):
                src = tf.extractfile(m)
                with open(dst + ".part", "wb") as fh:
                    while True:
                        buf = src.read(8 << 20)
                        if not buf:
                            break
                        fh.write(buf)
                os.replace(dst + ".part", dst)
            got += 1
            print(f"[{stream.total / 1e9:6.1f} GB, {stream.rate():.1f} MB/s] got {got}: {base}", flush=True)
        if stream.total / 1e9 >= a.max_gb:
            break
    print(f"done: {got} demos, streamed {stream.total / 1e9:.1f} GB")


if __name__ == "__main__":
    main()
