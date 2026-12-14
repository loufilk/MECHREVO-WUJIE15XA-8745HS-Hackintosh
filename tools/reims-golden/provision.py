"""Provision a single Golden Gate VM from a stopped, successfully assembled lab."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import boot
from builder import lab, WORK, check_image

IMG = '6af1800c6719cd3237d8f65dc90aed60e7869d63f819ef8659bf75b3a742a346'
FIRMWARE = 'bee34c6036ebd0e96562b7330d2d3ddf75e240cfc44a6d506a5ccb6390eafb91'


def check(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError('Unexpected input ' + path.name)


def firmware(root):
    folder = root/'boot27'
    cache = lab.local(WORK, 'office/cache/reims-util/edk2-ovmf-202608-1-any.pkg.tar.zst')
    check(cache, FIRMWARE)
    folder.mkdir(exist_ok=True)
    for name in ('OVMF_CODE', 'OVMF_VARS'):
        image = subprocess.check_output(['tar.exe', '-xOf', cache, 'usr/share/edk2/x64/'+name+'.4m.fd'])
        path = folder/(name+'.fd')
        if not path.exists():
            with path.open('xb') as f:
                f.write(image)
        check(path, hashlib.sha256(image).hexdigest())
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('sha256')
    args = parser.parse_args()
    root, ctl, env = lab.paths(WORK, 'golden')
    if Path.cwd().resolve() != root or not re.fullmatch('[a-f0-9]{64}', args.sha256):
        raise ValueError('Use the D drive lab and the digest displayed inside the builder')
    bundle = args.bundle.resolve(strict=True)
    if bundle.parent != root/'data' or not re.fullmatch(r'oc-\d+\.tgz', bundle.name):
        raise ValueError('Not a lab EFI export')
    img = Path(env['REIMS_CTL_QEMU']).with_name('qemu-img.exe')
    check(img, IMG)
    def run(*args):
        if args[0] == ctl:
            lab.require_migrations(lab.local(root, 'conf'))
        return subprocess.run(args, env=env, cwd=root, check=True, capture_output=True, encoding='utf8',
                              errors='replace').stdout
    def disk(path, size):
        check_image(json.loads(run(img, 'info', '--output=json', path)), size)
    dest = root/'golden27'
    rows = json.loads(run(ctl,'list','--json'))
    if dest.exists() or any(r['name']=='golden27' or r['state']!='stopped' for r in rows):
        raise ValueError('Existing destination or active builder')
    if 'qemu-system-' in run('tasklist.exe','/FO','CSV','/NH').lower():
        raise ValueError('A guest is still active')
    if shutil.disk_usage(root).free < 120*2**30:
        raise ValueError('Insufficient D drive space for full copy and testing')
    source = lab.local(root,'target101.qcow2')
    disk(source,101)
    run(img,'check','-q',source)
    fw = firmware(root)
    template = lab.local(root,'data/officeoc.raw')
    original = lab.local(WORK,'office/office26/opencore.qcow2')
    disk(original,1/8)
    if not template.exists():
        run(img,'convert','-O','raw',original,template)
    run(img,'compare','-q','-f','qcow2','-F','raw',original,template)
    raw = root/'merged27.raw'
    oc = fw/'opencore.qcow2'
    if raw.exists() or oc.exists():
        raise ValueError('Boot files already exist. Inspect before recreating.')
    boot.make(template,bundle,args.sha256,raw)
    run(img,'convert','-f','raw','-O','qcow2',raw,oc)
    run(img,'compare','-q','-f','qcow2','-F','raw',oc,raw)
    print('Copying standalone system disk', flush=True)
    run(ctl,'create','golden27','--dir',dest,'--disk',source,'--disk-mode','copy','--opencore',oc,
        '--memory','8G','--cpus','6','--gpu','1','--resolution','1280x800','--network','false','--audio','false')
    disk(dest/'disk.qcow2',101)
    disk(dest/'opencore.qcow2',1/8)
    run(img,'compare','-q',source,dest/'disk.qcow2')
    run(img,'compare','-q',oc,dest/'opencore.qcow2')
    print('Verified independent golden27 disk and OpenCore copy')


if __name__ == '__main__':
    main()
