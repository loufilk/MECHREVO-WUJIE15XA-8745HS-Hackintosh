"""Recover only the matched EFI archive from a detached local FAT16 transfer image."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import time

import boot
from builder import WORK, lab


def extract(fs, expected, directory):
    if not re.fullmatch('[0-9a-f]{64}',expected):
        raise ValueError('Use the sha256 digest displayed by the guest')
    # macOS can store FAT short names in uppercase. PyFatFS looks them up literally.
    entries = fs.listdir('/')
    def one(name):
        matches = [s for s in entries if s.isascii() and s.lower()==name]
        if len(matches)!=1:
            raise ValueError('Missing or ambiguous file '+name)
        return matches[0]
    checksum, archive = one('boot.sha256'), one('boot.tgz')
    if fs.getsize(checksum) > 128 or not 0 < fs.getsize(archive) < 96*2**20:
        raise ValueError('Unexpected file size')
    if fs.readbytes(checksum).split() != [expected.encode(), b'boot.tgz']:
        raise ValueError('Wrong transfer image')
    data = fs.readbytes(archive)
    if sha256(data).hexdigest() != expected:
        raise ValueError('Failed digest check')
    dest = directory/('oc-'+str(time.time_ns())+'.tgz')
    with dest.open('xb') as f:
        f.write(data)
    try:
        boot.read_bundle(dest,expected)
    except Exception:
        dest.unlink()
        raise
    return dest


def main():
    from pyfatfs.PyFatFS import PyFatFS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    parser.add_argument('sha256')
    args = parser.parse_args()
    root, _, _ = lab.paths(WORK,'golden')
    image = args.image.resolve(strict=True)
    if (Path.cwd().resolve()!=root or image.parent!=root/'offline'
            or not image.is_file() or image.suffix!='.img' or image.stat().st_size!=96*2**20):
        raise ValueError('Use a detached 96 MiB transfer image under golden/offline')
    with PyFatFS(str(image),read_only=True) as fs:
        print(extract(fs,args.sha256,lab.local(root,'data')).relative_to(root))


if __name__ == '__main__':
    main()
