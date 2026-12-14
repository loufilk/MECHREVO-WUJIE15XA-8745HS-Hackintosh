"""Make a separate boot image. Never edit the HAO disk or the 26 VM."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import struct
import tarfile

GFX = ['Graft.kext', 'ReimsGraphics.kext', 'RgfxGate.kext']
HAO = ['Lilu.kext', 'CryptexFixup.kext', 'IntelCommpage.kext', 'HaoExec.kext', 'VirtualSMC.kext']
CFG = '/EFI/OC/config.plist'


def read_bundle(path, digest):
    files = {}
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError('Wrong boot bundle')
        f.seek(0)
        with tarfile.open(fileobj=f, mode='r:gz') as archive:
            total = 0
            names = set()
            for entry in archive:
                p = PurePosixPath(entry.name)
                if (not p.parts or p.parts[0] != 'EFI' or '..' in p.parts
                        or '\\' in entry.name or ':' in entry.name):
                    raise ValueError('Unexpected EFI path')
                if entry.isdir():
                    continue
                name = '/' + p.as_posix()
                total += entry.size
                if not entry.isfile() or name.lower() in names or total > 96*2**20:
                    raise ValueError('Unexpected EFI bundle')
                names.add(name.lower())
                files[name] = archive.extractfile(entry).read()
    if CFG not in files or '/efi/boot/bootx64.efi' not in names:
        raise ValueError('No x86 bootloader')
    return files


def merge(files, driver_config, drivers):
    cfg = plistlib.loads(files[CFG])
    old = cfg['Kernel']['Add']
    loaded = [x['BundlePath'] for x in old if x['Enabled']]
    if any(k not in loaded for k in HAO) or not any(x['Enabled'] for x in cfg['Kernel']['Patch']):
        raise ValueError('OpenCore is missing HAO support')
    rows = [x for x in driver_config['Kernel']['Add'] if x['Enabled'] and x['BundlePath'] in GFX]
    if [x['BundlePath'] for x in rows] != GFX:
        raise ValueError('Wrong Reims template')
    for row in rows:
        k = row['BundlePath']
        prefix = '/EFI/OC/Kexts/' + k + '/'
        if k in [x['BundlePath'] for x in old] or any(s.startswith(prefix) for s in files):
            raise ValueError('Reims already present')
        for field in ['ExecutablePath', 'PlistPath']:
            if not drivers.get(prefix + row[field]):
                raise ValueError('Missing Reims driver file')
        files.update({s: b for s, b in drivers.items() if s.startswith(prefix)})
    cfg['Kernel']['Add'] = old + rows
    files[CFG] = plistlib.dumps(cfg, sort_keys=False)
    return files


def configure_picker(files, seconds):
    """Only change the visible OpenCore menu's automatic selection delay."""
    if type(seconds) is not int or not 1 <= seconds <= 15:
        raise ValueError('Expected 1 to 15 seconds')
    cfg = plistlib.loads(files[CFG])
    picker = cfg['Misc']['Boot']
    if not picker.get('ShowPicker') or picker.get('Timeout') != 15:
        raise ValueError('Unexpected HAO picker settings')
    picker['Timeout'] = seconds
    return files | {CFG:plistlib.dumps(cfg,sort_keys=False)}


def make(template, bundle, digest, output, picker_seconds=None):
    from pyfatfs.PyFatFS import PyFatFS
    # Only accept the raw 128 MiB GPT image exported by the lab. Use a new
    # regular file in this workspace. All FAT operations are on this output.
    root = Path.cwd().resolve()
    if not output.is_relative_to(root) or output.suffix != '.raw' or output.parent.resolve() != root:
        raise ValueError('Output must be a new raw file in the working directory')
    if not template.is_file() or template.stat().st_size != 128*2**20:
        raise ValueError('Unexpected template size')
    with template.open('rb') as src:
        hdr = src.read(2048)
        if hdr[512:520] != b'EFI PART' or struct.unpack_from('<Q', hdr, 1056)[0] != 2048:
            raise ValueError('Expected lab ESP')
    with PyFatFS(str(template), offset=2**20, read_only=True) as fs:
        config = plistlib.loads(fs.readbytes(CFG))
        drivers = {s: fs.readbytes(s) for s in fs.walk.files('/EFI/OC/Kexts')}
    files = merge(read_bundle(bundle, digest), config, drivers)
    if picker_seconds is not None:
        files = configure_picker(files,picker_seconds)
    with template.open('rb') as src, output.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    with PyFatFS(str(output), offset=2**20) as fs:
        fs.removetree('/EFI')
        for name, data in files.items():
            fs.makedirs(str(PurePosixPath(name).parent), recreate=True)
            fs.writebytes(name, data)
    with PyFatFS(str(output), offset=2**20, read_only=True) as fs:
        if any(fs.readbytes(name) != data for name, data in files.items()):
            raise ValueError('FAT verification failed')
    print('Verified', len(files), 'files in', output.name)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('template', type=Path)
    p.add_argument('bundle', type=Path)
    p.add_argument('sha256')
    p.add_argument('output', type=Path)
    p.add_argument('--picker-seconds', type=int)
    a = p.parse_args()
    make(a.template, a.bundle, a.sha256, a.output.absolute(),a.picker_seconds)
