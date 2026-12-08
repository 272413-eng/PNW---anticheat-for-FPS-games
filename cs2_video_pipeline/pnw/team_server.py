"""Read-only release server: only the four packages and public release metadata."""
import argparse
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from functools import partial
from urllib.parse import unquote,urlsplit


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        name=unquote(urlsplit(self.path).path).lstrip('/')
        allowed={'release.json','Get-TeamWorker.ps1','person01.zip','person02.zip','person03.zip','person04.zip'}
        if name not in allowed:self.send_error(404);return
        return super().do_GET()
    def do_HEAD(self):
        if unquote(urlsplit(self.path).path).lstrip('/') not in {'release.json','Get-TeamWorker.ps1','person01.zip','person02.zip','person03.zip','person04.zip'}:
            self.send_error(404);return
        return super().do_HEAD()
    def list_directory(self,path):self.send_error(404);return None


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--directory',required=True);ap.add_argument('--bind',default='127.0.0.1');ap.add_argument('--port',type=int,default=8765)
    args=ap.parse_args();root=Path(args.directory).resolve()
    if not (root/'release.json').exists():raise SystemExit('Build team packages first')
    with ThreadingHTTPServer((args.bind,args.port),partial(Handler,directory=str(root))) as server:
        print(f'Read-only team packages: http://{args.bind}:{args.port}',flush=True);server.serve_forever()


if __name__=='__main__':main()
