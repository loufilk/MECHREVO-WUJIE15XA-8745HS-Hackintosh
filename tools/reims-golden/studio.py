"""Promote the stopped virt8 test to an independent offline VM. Never overwrite a VM."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

from builder import WORK, check_image, lab
from provision import IMG, check

CODE = '2febd26c0b4cf95a636a941afa37d64a552723443ed9ac72f763f6840da98cb4'
GIB = 2**30


def checked_chain(chain, source, parent):
    """Reject a changed overlay, external payload or third level in the chain."""
    if len(chain) != 2:
        raise ValueError('Expected one test layer on the independent 101 GiB base')
    layer, base = chain
    check_image(base, 101)
    if (layer['format'] != 'qcow2' or layer['virtual-size'] != 101 * GIB or
            layer['backing-filename-format'] != 'qcow2' or
            Path(layer['filename']).resolve() != source or
            Path(layer['full-backing-filename']).resolve() != parent or
            Path(base['filename']).resolve() != parent or
            layer['format-specific']['data'].get('data-file') or
            any(i.get('dirty-flag') or i['format-specific']['data'].get('corrupt') for i in chain)):
        raise ValueError('Unexpected test disk or ancestry')


def profile(text):
    before = tomllib.loads(text)
    if (before['name'] != 'virt8' or before['cpus'] != 8 or before['memory_mib'] != 8192 or
            before['display'] != {'resolution': '1280x800', 'borderless': False, 'refresh_rate': 60} or
            before['logs']['enabled'] is not False or before['audio']['enabled'] is not False):
        raise ValueError('Unrecognized source profile')
    # Let the window backend read the actual host refresh rate at launch.
    result = re.sub('(?m)^name = "virt8"$', 'name = "studio27"', text, count=1)
    result = re.sub('(?m)^refresh_rate = 60\n', '', result, count=1)
    before['name'] = 'studio27'
    del before['display']['refresh_rate']
    if tomllib.loads(result) != before:
        raise ValueError('Unexpected profile edit')
    return result


def main():
    parent, ctl, env = lab.paths(WORK, 'studio')
    workbench = lab.local(WORK, 'lab27')
    if Path.cwd().resolve() != workbench or parent.exists():
        raise ValueError('Run from lab27 with a new studio destination')
    if shutil.disk_usage(WORK).free < 120*GIB:
        raise ValueError('Insufficient space for the standalone copy and reserve')
    source = lab.local(workbench, 'runs/virt8')
    base = lab.local(workbench, 'base/disk.qcow2')
    disk = lab.local(source, 'disk.qcow2')
    image = Path(env['REIMS_CTL_QEMU']).with_name('qemu-img.exe')
    check(image, IMG)
    engine = lab.local(workbench, 'chain')
    from va_caps import STUDIO_DLLS
    lab.verify_files(engine, lab.STUDIO_HASHES)
    lab.verify_files(lab.local(engine, 'qemu/bin'), STUDIO_DLLS)
    config = profile(lab.local(source, 'vm.toml').read_text(encoding='utf-8'))
    lab.validate(tomllib.loads(config), source, 'studio27')
    check(source/'OVMF_CODE.fd', CODE)
    if (source/'OVMF_VARS.fd').stat().st_size != 540672:
        raise ValueError('Unexpected size of firmware variables')

    def run(*args):
        return subprocess.run(args, env=env, cwd=workbench, encoding='utf8', errors='replace',
                              check=True, capture_output=True).stdout

    def idle():
        if 'qemu-system-' in run('tasklist.exe', '/FO', 'CSV', '/NH').lower():
            raise ValueError('Shut down all test VMs first')

    def standalone(path, gib):
        check_image(json.loads(run(image, 'info', '-f', 'qcow2', '--output=json', path)), gib)
        run(image, 'check', '-q', '-f', 'qcow2', path)

    idle()
    checked_chain(json.loads(run(image, 'info', '-f', 'qcow2', '--backing-chain', '--output=json', disk)),
                  disk, base)
    standalone(base, 101)
    standalone(source/'opencore.qcow2', 1/8)
    run(image, 'check', '-q', '-f', 'qcow2', disk)
    parent.mkdir()
    for folder in ('tmp', 'conf', 'data', 'cache', 'logs'):
        (parent/folder).mkdir()
    conf = parent/'conf'
    lab.require_migrations(conf, initializing=True)
    if json.loads(run(ctl, 'list', '--json')):
        raise ValueError('Expected a new registry')
    lab.require_migrations(conf)
    shutil.copytree(engine, parent/'chain')
    lab.paths(WORK, 'studio', video=True)
    vm = parent/'studio27'
    vm.mkdir()
    for name in ('OVMF_CODE.fd', 'OVMF_VARS.fd', 'opencore.qcow2'):
        with (source/name).open('rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        shutil.copyfile(source/name, vm/name)
        check(vm/name, digest)
    (vm/'vm.toml').write_text(config, encoding='utf8')
    idle()
    print('Converting the independent 101 GiB disk', flush=True)
    run(image, 'convert', '-f', 'qcow2', '-O', 'qcow2', disk, vm/'disk.qcow2')
    print('Checking the new drives and comparing all guest-visible data', flush=True)
    for name, size in [('disk.qcow2', 101), ('opencore.qcow2', 1/8)]:
        standalone(vm/name, size)
        run(image, 'compare', '-q', '-f', 'qcow2', '-F', 'qcow2', source/name, vm/name)
    idle()
    lab.validate(tomllib.loads(config), vm, 'studio27')
    lab.require_migrations(conf)
    with (conf/'vms.toml').open('x', encoding='utf-8') as f:
        f.write(f"[[vm]]\nname = \"studio27\"\ndir = '{vm}'\n")
    row = lab.registry(json.loads(run(ctl, 'list', '--json')), 'studio27', vm)
    if row['state'] != 'stopped' or row.get('pid'):
        raise ValueError('Unexpected VM state')
    print('Verified studio27. No VM started.')


if __name__ == '__main__':
    main()
