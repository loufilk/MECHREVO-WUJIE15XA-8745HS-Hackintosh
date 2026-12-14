"""Read-only allowlist for a disposable WHPX builder. Bind to Windows loopback only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hashlib
from assets import manifest, IPSW
import time

ROOT = Path.cwd().resolve()
TOOLS = Path(__file__).resolve().parent
PORT = 33576
KIT = '979f1be555fe85601806f0dd046b076a791982608882e0710fa876052893aa14'


def routes():
    p = manifest(ROOT)
    v = p['golden_gate']
    files = {'/start': TOOLS/'start.sh', '/run': TOOLS/'run.sh', '/build.py': TOOLS/'build.py',
             '/driver.py': ROOT/'src/gg/tools/guest_assemble_driver.py',
             '/GoldenGateKit-macos.tar.gz': ROOT/'cache/GoldenGateKit-macos.tar.gz',
             '/source.ipsw': ROOT.parent/'reims'/IPSW}
    tp = p['third_party_downloads']
    entries = [p['ipsw_tool']['macos'],*tp['python_site_wheels'],
               *(a for a in tp.values() if isinstance(a,dict))]
    for sha in [e['sha256'] for e in entries] + [v['donor_kdk_sha256'],v['donor_installer_sha256']]:
        if len(sha) != 64 or any(c not in 'abcdef0123456789' for c in sha):
            raise ValueError("Unexpected hash")
        files['/sha256/'+sha] = ROOT/'cache/sha256'/sha
    files['/python'] = files['/sha256/'+tp['python_x86_64']['sha256']]
    return files


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        src = self.server.files.get(self.path)
        if not src or not src.is_file():
            self.send_error(404)
            return
        with src.open('rb') as f:
            self.send_response(200)
            self.send_header('Content-Length',str(src.stat().st_size))
            self.end_headers()
            print(time.strftime('%H:%M:%S'), 'GET', src.name[:28],flush=True)
            try:
                while block := f.read(1024*1024):
                    self.wfile.write(block)
            except (ConnectionResetError, BrokenPipeError):
                print('transfer interrupted',src.name,flush=True)

    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length',0))
        except ValueError:
            self.send_error(400)
            return
        if self.path not in ('/progress','/upload-oc','/result') or not 0<n<=(
                64*1024**2 if self.path=='/upload-oc' else 65536):
            self.send_error(400)
            return
        buf = self.rfile.read(n)
        if len(buf)!=n:
            self.send_error(400)
            return
        if self.path == '/upload-oc':
            if not buf.startswith(b'\x1f\x8b'):
                self.send_error(400)
                return
            with (ROOT/'data'/('oc-%d.tgz'%time.time_ns())).open('xb') as dst:
                dst.write(buf)
        else:
            with (ROOT/'logs/guest.log').open('ab') as dst:
                dst.write(buf+b'\n')
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'OK')


if __name__=='__main__':
    if ROOT.drive.upper()!='D:' or ROOT.name!='golden':
        raise SystemExit('Run in the D drive golden workspace')
    files = routes()
    with files['/GoldenGateKit-macos.tar.gz'].open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=KIT:
            raise ValueError('Unexpected assembly kit')
    with ThreadingHTTPServer(('127.0.0.1',PORT),Handler) as http:
        http.files = files
        print('Ready',flush=True)
        http.serve_forever()
