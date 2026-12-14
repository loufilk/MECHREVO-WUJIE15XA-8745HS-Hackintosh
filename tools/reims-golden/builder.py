"""Create or check isolated qcow2 copies. This command never writes a Mac volume."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import shutil
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'reims-office'))
import office26 as lab

WORK = Path(r'D:\Reims-macOS27\work')
DISKS = [('work123.qcow2', 123, 'ggwork', 'GGWORK01'),
         ('target101.qcow2', 101, 'ggtarget', 'GGTARGET01')]


def check_image(info, gib):
    if (info['format'] != 'qcow2' or info['virtual-size'] != gib*2**30
            or 'backing-filename' in info or 'full-backing-filename' in info
            or info.get('format-specific', {}).get('data', {}).get('data-file')):
        raise ValueError('Expected a standalone qcow2 at the exact lab capacity')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['create', 'start', 'check', 'stop'])
    args = ap.parse_args()
    root, ctl, env = lab.paths(WORK, 'golden')
    for sub in ('tmp', 'conf', 'data', 'cache', 'logs'):
        lab.local(root, sub).mkdir(exist_ok=True, parents=True)
    img = Path(env['REIMS_CTL_QEMU']).with_name('qemu-img.exe')
    name = 'builder26'
    vm = lab.local(root, name)
    def call(*args, capture=False):
        if args[0] == ctl:
            lab.require_migrations(lab.local(root, 'conf'), initializing=(
                args[1:] == ('list','--json') and not (root/'golden27').exists() and not vm.exists()))
        return subprocess.run(args, env=env, cwd=root, check=True, encoding='utf8',
                              errors='replace', stdout=subprocess.PIPE if capture else None).stdout
    def check(path, gib):
        check_image(json.loads(call(img, 'info', '--output=json', path, capture=True)), gib)
    rows = json.loads(call(ctl, 'list', '--json', capture=True))
    if args.action == 'stop':
        if lab.registry(rows, name, vm)['state'] != 'running':
            raise ValueError('No running builder')
        call(ctl, 'stop', name, '--timeout', '0')
        return
    if 'qemu-system-' in call('tasklist.exe', '/FO', 'CSV', '/NH', capture=True).lower():
        raise ValueError('Shut down the other VM first')
    lab.capacity(*lab.resources(), shutil.disk_usage(root).free // lab.MIB, 8192)
    if args.action == 'create':
        if vm.exists() or any(r['name'] == name for r in rows) or any((root/d[0]).exists() for d in DISKS):
            raise ValueError('Existing lab. Refusing to overwrite it.')
        if shutil.disk_usage(root).free < 275*2**30:
            raise ValueError('Need room for the full lab on D')
        src = lab.local(WORK, 'office/office26')
        check(lab.local(src, 'disk.qcow2'), 96)
        check(lab.local(src, 'opencore.qcow2'), 1/8)
        call(ctl, 'create', name, '--dir', vm, '--disk', src/'disk.qcow2',
             '--disk-mode', 'copy', '--opencore', src/'opencore.qcow2', '--memory', '8G',
             '--cpus', '6', '--gpu', '1', '--resolution', '1280x800', '--network', 'true', '--audio', 'false')
        for filename, size, _, _ in DISKS:
            call(img, 'create', '-f', 'qcow2', root/filename, f'{size}G')
    else:
        if lab.registry(rows, name, vm)['state'] != 'stopped':
            raise ValueError('Expected a stopped builder')
    with (vm/'vm.toml').open('rb') as f:
        lab.validate(tomllib.load(f), vm, name)
    check(vm/'disk.qcow2', 96)
    check(vm/'opencore.qcow2', 1/8)
    extra = []
    for filename, gib, device, serial in DISKS:
        path = lab.local(root, filename)
        check(path, gib)
        extra.append(f'-drive if=none,id={device},file={path.as_posix()},format=qcow2 '
                     f'-device nvme,drive={device},serial={serial}')
    flags = [name, '--headless', '--extra-args=' + ' '.join(extra)]
    cmd = call(ctl, 'command', *flags, capture=True)
    lab.verify_command(cmd)
    if any(k in cmd.lower() for k in ('office26', 'arm27', 'snapshot=on', '-snapshot')) or any(
            cmd.count(s) != 1 for _, _, _, s in DISKS):
        raise ValueError('Invalid builder disk mapping')
    if args.action == 'start':
        call(ctl, 'start', *flags)
    else:
        print('Builder image layout and WHPX command verified')


if __name__ == '__main__':
    main()
