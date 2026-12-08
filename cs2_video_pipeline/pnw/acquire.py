"""Bounded, resumable HTTP acquisition. No archive or executable is auto-run."""
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import time
import urllib.request


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
        from urllib.parse import urlsplit
        if redirect and urlsplit(req.full_url).netloc != urlsplit(newurl).netloc:
            redirect.remove_header('Authorization')
        return redirect


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def atomic_json(path, value):
    """Replace a JSON snapshot, tolerating briefly locked Windows readers."""
    path = Path(path)
    payload = json.dumps(value, indent=2, ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            output.write(payload)
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * 2 ** attempt)
    finally:
        # Never remove another writer's temporary snapshot or the old target.
        tmp.unlink(missing_ok=True)


def download(asset, max_bytes, retries=3):
    path = Path(asset['path'])
    size, expected = asset['size'], asset.get('sha256')
    if size > max_bytes:
        raise ValueError('Asset exceeds byte budget')
    path.parent.mkdir(parents=True, exist_ok=True)
    receipt = path.with_suffix(path.suffix + '.receipt.json')
    if path.exists() and path.stat().st_size == size:
        digest = sha256(path)
        prior = json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {}
        if digest == (expected or prior.get('sha256')):
            logging.info('cache hit %s', path)
            return path
    part = path.with_suffix(path.suffix + '.part')
    for attempt in range(retries):
        try:
            offset = part.stat().st_size if part.exists() else 0
            if offset > size:
                raise ValueError('Partial file larger than expected')
            if offset < size:
                headers = {'Range': f'bytes={offset}-'} if offset else {}
                # Optional auth is scoped to the original host; never log tokens.
                if asset['url'].startswith('https://huggingface.co/') and os.getenv('HF_TOKEN'):
                    headers['Authorization'] = 'Bearer ' + os.environ['HF_TOKEN']
                with urllib.request.build_opener(SafeRedirect()).open(urllib.request.Request(asset['url'], headers=headers), timeout=60) as r:
                    if r.status == 206:
                        if not r.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                            raise ValueError('Invalid Content-Range')
                    else:
                        offset = 0  # Server ignored Range: safely restart.
                    with part.open('ab' if offset else 'wb') as f:
                        total = offset
                        while b := r.read(256 * 1024):
                            total += len(b)
                            if total > size or total > max_bytes:
                                raise ValueError('Response exceeds declared size/budget')
                            f.write(b)
            if part.stat().st_size != size:
                raise ValueError('Incomplete download')
            digest = sha256(part)
            if expected and digest != expected:
                part.unlink()
                raise ValueError('SHA256 mismatch')
            part.replace(path)
            from datetime import datetime, timezone
            atomic_json(receipt, dict(asset=asset, sha256=digest, retrieved_at=datetime.now(timezone.utc).isoformat()))
            logging.info('downloaded %s sha256=%s', path, digest)
            return path
        except Exception:
            logging.exception('download attempt %d failed for %s', attempt + 1, path)
            if attempt + 1 == retries:
                raise
            time.sleep(2 ** attempt)


def plan(assets, max_bytes, max_files):
    total = sum(a['size'] for a in assets)
    if len(assets) > max_files or total > max_bytes:
        raise ValueError('Plan exceeds aggregate file/byte limit')
    # Conservative bound for pilot: raw + copy/extraction + normalized + temporary output.
    return dict(files=len(assets), raw_bytes=total, estimated_peak_bytes=total * 4,
                free_bytes=shutil.disk_usage('.').free, extraction_size_known=False,
                assets=assets)
