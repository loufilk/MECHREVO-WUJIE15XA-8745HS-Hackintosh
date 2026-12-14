#!/bin/bash
# Only for the standalone builder copy. No shared or pass-through disks.
set -euo pipefail
base=http://10.0.2.2:33576
stage=/private/var/tmp/gglab
if [ ! -d "$stage" ]; then mkdir -m 700 "$stage"; fi
cd "$stage"
if [ ! -x bin/python3.12 ]; then
    curl -fsS "$base/python" -o py.tgz
    echo '0d6a4a299908123f00bc844df737603f047ff9eba14fda6cad83f3cf3cb3a2af  py.tgz' | shasum -a 256 -c -
    tar xzf py.tgz --strip-components=1
fi
bin/python3.12 -IB - <<'PY'
import subprocess as sp, plistlib, pathlib, re, os
def read(*args):
    return plistlib.loads(sp.check_output(args))
def check(condition):
    if not condition:raise SystemExit("Unexpected disk layout. No formatting.")
drives=read('diskutil','list','-plist','physical')['AllDisksAndPartitions']
check(len(drives)==4)
found={}
for entry in drives:
    key=entry['DeviceIdentifier']
    check(re.fullmatch(r'disk[0-9]+',key))
    info=read('diskutil','info','-plist',key)
    total=info['TotalSize']
    if total in (123*2**30,101*2**30):
        check(info['Internal'] and info['MediaName'].startswith('QEMU NVMe'))
    print(key,total,info.get('MediaName'),len(entry.get('Partitions',[])),flush=True)
    check(total not in found and info.get('WholeDisk',info.get('Whole',False)))
    found[total]=entry
GiB=2**30
check(set(found)=={128*2**20,96*GiB,101*GiB,123*GiB})
check(found[96*GiB].get('Partitions') and found[128*2**20].get('Partitions'))
check(not found[101*GiB].get('Partitions'))
tree=sp.check_output(['ioreg','-lw0','-p','IOService'])
for n,serial in ((123,'GGWORK01'),(101,'GGTARGET01')):
    check(serial.encode() in tree)
    drive=found[n*GiB]['DeviceIdentifier']
    pathlib.Path(serial).write_text(drive)
if not found[123*GiB].get('Partitions'):
    check(not pathlib.Path('/Volumes/GGWORK').exists())
    sp.run(['diskutil','eraseDisk','APFS','GGWORK','/dev/'+found[123*GiB]['DeviceIdentifier']],check=True)
check(pathlib.Path('/Volumes/GGWORK').is_mount())
vol=read('diskutil','info','-plist','/Volumes/GGWORK')
check(vol.get('VolumeName')=='GGWORK' and vol.get('TotalSize',0)>119*GiB)
container=vol.get('ParentWholeDisk',vol.get('APFSContainerReference'))
apfs=read('diskutil','apfs','list','-plist')
matches=[d for d in apfs['Containers'] if d['ContainerReference']==container]
check(len(matches)==1 and [s['DeviceIdentifier'] for s in matches[0]['PhysicalStores']]==[found[123*GiB]['DeviceIdentifier']+'s2'])
print('Workspace checked',flush=True)
PY
cd /Volumes/GGWORK
if [ ! -e source.ipsw ]; then
    curl -fsS "$base/source.ipsw" -o source.ipsw.part
    echo '233e85a09887579d47d0b195e7db72be7f204261059c6946f719acf6b300814f  source.ipsw.part' | shasum -a 256 -c -
    mv source.ipsw.part source.ipsw
fi
echo SOURCE_READY
