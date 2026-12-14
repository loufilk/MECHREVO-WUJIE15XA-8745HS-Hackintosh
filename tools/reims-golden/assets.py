"""Pin the lab inputs. Use only in the isolated D drive workspace on Windows."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

PINS = '79dfb0afb6e8e7da0cac89d0449d2e7fc2c2449c9c0b8807746063ffc2424083'
IPSW = 'UniversalMac_27.2.1_26B131_Restore.ipsw'


def manifest(root):
    raw = (root/'src/gg/manifest/pins.json').read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != PINS:
        raise ValueError('Expected the Golden Gate manifest at 5821cb1062')
    return json.loads(raw)


def inputs(pins):
    gold = pins['golden_gate']
    yield 'ipsw', gold['ipsw_url'], gold['ipsw_sha256']
    for name in ['kdk', 'installer']:
        key = 'donor_' + name
        yield name, gold[key+'_url'], gold[key+'_sha256']
    tool = pins['ipsw_tool']['macos']
    yield 'ipsw_tool', tool['url'], tool['sha256']
    for key, value in pins['third_party_downloads'].items():
        for index, item in enumerate(value if isinstance(value, list) else [value]):
            yield key + str(index), item['url'], item['sha256']


def fetch(root, name, url, expected):
    if not re.fullmatch('[0-9a-f]{64}', expected) or urlsplit(url).scheme != 'https':
        raise ValueError('Unpinned or non-HTTPS object')
    dst = root.parent/'reims'/IPSW if name == 'ipsw' else root/'cache/sha256'/expected
    dst.parent.mkdir(exist_ok=True, parents=True)
    src = dst
    if not dst.is_file():
        src = dst.with_suffix('.part')
        subprocess.run(['curl.exe', '-q', '-fsSL', '--proto', '=https', '--retry', '2',
                        '--connect-timeout', '15', '--speed-time', '40', '--speed-limit', '1024',
                        '--max-time', '3600', '-C', '-', '-o', str(src), url], check=True)
    with src.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
            raise ValueError('Bad digest for ' + name)
    if src != dst:
        src.rename(dst)
    print(name, 'verified', dst.stat().st_size, flush=True)


if __name__ == '__main__':
    root = Path.cwd().resolve()
    if root.drive.upper() != 'D:' or root.name != 'golden':
        raise SystemExit('Run in the D drive golden workspace')
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda job: fetch(root, *job), inputs(manifest(root))))
