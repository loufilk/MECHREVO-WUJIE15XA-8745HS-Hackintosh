"""Run inside the isolated builder. Check disk identities and build inputs at each stage."""
import sys
import os
from pathlib import Path
import subprocess as sp
import hashlib
import plistlib
import shutil
import runpy
import json
import tarfile
import tempfile
import time
from contextlib import contextmanager

LAB = Path('/private/var/tmp/gglab')
ROOT = Path('/Volumes/GGWORK')
WORK = ROOT/'build'
KIT = WORK/'kit'
PATCH = KIT/'hao-patcher'
STORE = PATCH/'store'
ART = STORE/'artifacts'
PIPE = PATCH/'pipeline'
COMMON = PIPE/'inputs/common'
TAHOE = PIPE/'inputs/25G342'
GOLD = PIPE/'inputs/golden/26B131'
BASE = 'http://10.0.2.2:33576'
PY = [sys.executable,'-I','-B','-u']
KIT_SHA = '979f1be555fe85601806f0dd046b076a791982608882e0710fa876052893aa14'
DRIVER_SHA = '4cd1f28bcf14baa1cf44ab70c49fa776dc4a7e79324a29fbfb3966f1fa5577f7'


def digest(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def checked_disk(kind, size):
    name = (LAB/kind).read_text().strip()
    require(name.startswith('disk') and name[4:].isdigit(),'unexpected guest disk')
    info = plistlib.loads(sp.check_output(['diskutil','info','-plist',name]))
    require(info['WholeDisk'] and info['TotalSize']==size*(2**30)
            and info['MediaName'].startswith('QEMU NVMe') and info['Internal'], 'disk identity changed')
    return name


def layout():
    require(sys.platform=='darwin' and os.uname().machine=='x86_64' and os.geteuid()==0,
            'Expected an isolated x86 macOS builder')
    require(ROOT.is_mount() and not ROOT.is_symlink(),'Work volume unavailable')
    workdisk = checked_disk('GGWORK01',123)
    target = checked_disk('GGTARGET01',101)
    plist = plistlib.loads(sp.check_output(['diskutil','list','-plist','physical']))
    rows = {d['DeviceIdentifier']: d for d in plist['AllDisksAndPartitions']}
    require(len(rows)==4 and not rows[target].get('Partitions'), 'target is not an empty lab disk')
    expected={128*2**20,96*2**30,101*2**30,123*2**30}
    require({r['Size'] for r in rows.values()}==expected,'unknown disk in builder')
    require(all(r.get('Partitions') for k,r in rows.items() if k!=target),'another blank disk')
    info = plistlib.loads(sp.check_output(['diskutil','info','-plist',str(ROOT)]))
    tree = plistlib.loads(sp.check_output(['diskutil','apfs','list','-plist']))
    owners = [c for c in tree['Containers'] if c['ContainerReference']==info['ParentWholeDisk']]
    require(len(owners)==1 and [s['DeviceIdentifier'] for s in owners[0]['PhysicalStores']]==[workdisk+'s2'],
            'GGWORK is not the lab workspace')
    return target


def step(title):
    print('STEP',title,'free GiB',round(shutil.disk_usage(ROOT).free/2**30,1),flush=True)


def run(*args,cwd=PATCH,**kw):
    return sp.run([str(a) for a in args],cwd=cwd,check=True,**kw)


def stage(name, directory, callback, required):
    stamp = WORK/('.ok-'+name)
    if stamp.is_file() and all(p.exists() for p in required):
        return
    step(name)
    if directory and directory.exists():
        require(directory.resolve().is_relative_to(WORK.resolve()) and directory.resolve()!=WORK.resolve(),
                'Refusing to relocate outside the work volume')
        directory.rename(directory.with_name(directory.name+'.failed-'+str(time.time_ns())))
    callback()
    require(all(p.exists() for p in required),'incomplete '+name)
    stamp.write_text('ok')


def extract(archive, dst):
    dst.mkdir(parents=True,exist_ok=False)
    with tarfile.open(archive,'r:gz') as tf:
        tf.extractall(dst,filter='data')


def prepare():
    step('source verification')
    driver = LAB/'driver.py'
    require(digest(driver)==DRIVER_SHA,'Unexpected upstream builder')
    mod = runpy.run_path(str(driver))
    fetch = mod['fetch']
    arc = fetch(BASE+'/GoldenGateKit-macos.tar.gz',WORK/'kit.tgz',KIT_SHA)
    stage('kit',KIT,lambda:extract(arc,KIT),[KIT/'pins.json',PIPE/'lock.py'])
    pins = json.loads((KIT/'pins.json').read_text())
    gg = pins['golden_gate']
    require(gg['build']=='26B131' and gg['donor_build']=='25G342','kit build mismatch')
    def asset(obj, dest):
        return fetch(BASE+'/sha256/'+obj['sha256'],dest,obj['sha256'])
    ipsw=ROOT/'source.ipsw'
    tool=pins['ipsw_tool']['macos']
    tool_arc=asset(tool,WORK/tool['file'])
    tools=WORK/'ipsw-bin'
    stage('ipsw-tool',tools,lambda:extract(tool_arc,tools),[tools/'ipsw'])
    os.environ['PATH']=str(tools)+':'+os.environ.get('PATH','')
    tp=pins['third_party_downloads']
    step('packages')
    for item in [*(v for v in tp.values() if isinstance(v,dict)),*tp['python_site_wheels']]:
        asset(item,PATCH/item['relpath'])
    kdk=STORE/'inputs/kdk-25G342/Kernel_Debug_Kit_26.7.3_build_25G342.dmg'
    fetch(BASE+'/sha256/'+gg['donor_kdk_sha256'],kdk,gg['donor_kdk_sha256'])
    step('assembly inputs')
    mod['stage_ci_ours_artifacts'](PATCH,KIT,COMMON,TAHOE,GOLD)
    def seal(lock,name,path):
        mod['seal_local_lock_row'](PATCH,lock,name,path)
    output=ART/'golden-gate-userspace'
    payload=output/'payload'
    def unpack():
        require(ipsw.stat().st_size==25595954706,'missing IPSW')
        require(digest(ipsw)==gg['ipsw_sha256'],'IPSW hash mismatch')
        run(*PY,PIPE/'unpack/ipsw-stream','--ipsw',ipsw,'--board','j293ap','--out',output,
            '--trust-local','--ipsw-tool',tools/'ipsw')
    stage('userspace',output,unpack,[payload/(role+'.dmg') for role in ('filesystem','os','app','rosetta')])
    # The reference lock excludes only the generated userspace.json. Retain its
    # digest and let lock.py verify the copy again when staging for assembly.
    ref='060bd378064461f4778fb3c312dffc7f181a1a0d3f534bdf76fefb4ba7798038'
    row=GOLD/'golden_gate_userspace'
    if (ref+' '+payload.relative_to(PATCH).as_posix()) not in row.read_text().splitlines():
        seal(GOLD,'golden_gate_userspace',payload)
    require(row.read_text().splitlines()[-1].split()[0]==ref,'payload differs from HAO reference')
    step('userspace ready')
    return mod,pins,seal,payload,kdk


@contextmanager
def image(path):
    with tempfile.TemporaryDirectory(dir=WORK,prefix='read-') as temp:
        point=Path(temp)/'image'
        point.mkdir()
        os.chmod(temp,0o755)
        run('hdiutil','attach','-nobrowse','-readonly','-owners','off','-mountpoint',point,path)
        try:
            yield point
        finally:
            run('hdiutil','detach',point)


def system_files(mod,pins,seal,payload,kdk):
    kernel = ART/'darwin27-kernel'
    site = ART/'python-site'
    efi = ART/'qemu-reference-efi'
    tp = pins['third_party_downloads']
    def item(key):
        return PATCH/tp[key]['relpath']
    def owned(key):
        return next((STORE/'ours'/key).iterdir())
    stage('site',site,lambda:run(*PY,PIPE/'python-site','make',site,COMMON),[site/'site'])
    seal(COMMON,'python_site',site/'site')
    stage('reference',efi,lambda:run(*PY,PIPE/'unpack/qemu-reference',efi,'--opencore',
          item('opencore_1_0_5'),'--oclp-source',owned('oclp_source'),'--hfsplus',
          item('ocbinarydata_hfsplus'),'--virtualsmc',item('virtualsmc_1_3_8')),[efi/'EFI/OC/config.plist'])
    seal(TAHOE,'qemu_reference_efi',efi)
    with image(payload/'filesystem.dmg') as system, image(payload/'rosetta.dmg') as ros:
        stage('kernel',kernel,lambda:run(*PY,PATCH/'tools/kernel-foundation/make','kernel',
              '--kernel',system/'System/Library/Kernels/kernel','--out',kernel),[kernel/'payload/kernel'])
        seal(GOLD,'darwin27_kernel',kernel/'payload/kernel')
        x86 = ros/'System/Library/dyld'
        images = WORK/'cache-images.txt'
        if not images.exists():
            run(*PY,PIPE/'unpack/cache-images','list',x86/'dyld_shared_cache_x86_64',images)
        rt = ART/'hao-runtime'
        def runtime():
            uid=int(os.environ['SUDO_UID'])
            gid=int(os.environ['SUDO_GID'])
            require(uid>=501 and gid>0,'requires the unprivileged test account')
            run('ditto',KIT/'ours/hao_runtime_public',rt)
            run('chown','-R',f'{uid}:{gid}',rt)
            scratch=Path(tempfile.mkdtemp(prefix='gg-user-',dir='/private/var/tmp'))
            os.chown(scratch,uid,gid)
            os.chmod(scratch,0o700)
            user_py=WORK/'runtime-python'
            if not user_py.exists():
                user_py.mkdir()
                run('tar','xzf',item('python_x86_64'),'-C',user_py,'--strip-components=1')
            with image(payload/'os.dmg') as os_mount, image(payload/'app.dmg') as apps:
                run(user_py/'bin/python3.12','-I','-B',rt/'tools/hao-runtime-on-mac',
                    '--cryptex','OS='+str(os_mount),'--cryptex','App='+str(apps),system,x86,rt,
                    cwd=rt,user=uid,group=gid,extra_groups=[],env={
                       'HOME':'/Users/reimslab','PATH':'/usr/bin:/bin:/usr/sbin:/sbin','TMPDIR':str(scratch)})
        stage('runtime',rt,runtime,[rt/'payload/replace/dyld',rt/'payload/embed/stubs'])
        seal(GOLD,'hao_runtime',rt/'payload')
        bundle=STORE/'inputs/25G342/donor-inputs'
        def unpack_donor():
            step('verifying InstallAssistant')
            key=pins['golden_gate']['donor_installer_sha256']
            pkg=LAB/'InstallAssistant.pkg'
            mod['fetch'](BASE+'/sha256/'+key,pkg,key)
            # Upstream donor-inputs has a python3.14 shebang. CPython 3.12
            # on macOS lacks this Darwin stat bit. Keep the same metadata
            # decisions as 3.14, in the donor extraction subprocess only.
            compat=('import runpy,stat,sys; '
                    'stat.SF_RESTRICTED=getattr(stat,"SF_RESTRICTED",0x00080000); '
                    'sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name="__main__")')
            run(*PY,'-c',compat,PIPE/'unpack/donor-inputs',pkg,bundle,
                '--requirements',PATCH/'tools/tahoe-donors/recipes/intel-donors.json',
                '--kdk',kdk,'--ripatch',owned('ripatch'),'--target-system',system,
                '--target-cache-images',images,'--installer-sha256',key)
        stage('donor-inputs',bundle,unpack_donor,[bundle/'recipe.json',bundle/'tree/usr/bin/kmutil'])
    seal(TAHOE,'tahoe_kmutil',bundle/'tree/usr/bin/kmutil')
    cache=bundle/'out/os-cache'
    seal(TAHOE,'tahoe_os_cache_x86_64h',cache/'dyld_shared_cache_x86_64h')
    kc=ART/'tahoe-kc-builder'
    stage('kc-builder',kc,lambda:run(*PY,PIPE/'unpack/kc-builder',kc,'--inputs',TAHOE),
          [kc/'libKernelCollectionBuilder.dylib'])
    seal(TAHOE,'tahoe_kc_builder',kc/'libKernelCollectionBuilder.dylib')
    for role in ['native','extensions','driverkit','boot','recovery']:
        row='tahoe_'+role+'_donors'
        out=ART/row
        extra=['--tree',bundle/'tree']
        if role in ('native','extensions'):
            extra+=['--metadata',bundle/'lists/sys.tsv','--links',bundle/'zip/AssetData/payloadv2/links.txt']
            if role=='native':extra+=['--cache',cache]
        elif role=='driverkit':
            extra=['--source',bundle/'out/driverkit','--metadata',bundle/'lists/sys.tsv']
        else:
            extra+=['--unpack',bundle,'--map',bundle/'preboot-recovery-map.tsv']
        stage(role,out,lambda:run(*PY,PATCH/'tools/tahoe-donors/make',role,
               '--recipe',bundle/'recipe.json','--output',out,*extra),[out/'payload'])
        seal(GOLD,row,out)


def staging(payload):
    # Same APFS volume, so large payload images are cloned. Keep all checked
    # copies mounted for the entire install. No nested virtualization.
    dest=WORK/'staging'
    share=dest/'share'
    def make():
        require(shutil.disk_usage(WORK).free>24*2**30,'need at least 24 GiB free on GGWORK')
        env=dict(os.environ,PATH=str(LAB/'bin')+':'+os.environ['PATH'],
                 HAO_DISK_FLOOR_GB='8',KIT_ON_DRIVE=str(payload.parent))
        run(*PY,PIPE/'golden-run',PIPE/'assemblies/generic-26B131.json','--work',dest,
            '--stage-kit','--no-cryptex-cache','--link-on-target',env=env)
    stage('staging',dest,make,[share/'kit.json',share/'assembly-source/golden-assemble.sh'])
    return share


def assemble(share, target):
    require(target==layout(),'disk mapping changed')
    serials=sp.check_output(['ioreg','-lw0','-p','IOService'])
    require(b'GGWORK01' in serials and b'GGTARGET01' in serials,'lab NVMe missing')
    source=share/'assembly-source'
    identity=runpy.run_path(str(source/'golden-image.py'))['disk_identity']
    actual=identity(lambda *a: plistlib.loads(sp.check_output(a)),target)
    require(actual['size']==101*2**30 and not actual['partitions'],'not a blank GGTARGET01')
    ident=WORK/'install-disk.json'
    ident.write_text(json.dumps(actual))
    step('assemble '+target)
    run('/bin/sh',source/'golden-assemble.sh',share,WORK/'job',
        '--disk',target,'--confirm-disk',target,'--disk-identity',ident,'--no-cryptex-cache',
        env=dict(os.environ,PATH=str(LAB/'bin')+':'+os.environ['PATH']))


def export_boot():
    source=WORK/'job/work/boot-efi/payload/EFI'
    require((source/'OC/config.plist').is_file(),'no matching OpenCore export')
    out=LAB/'boot.tgz'
    with tarfile.open(out,'w:gz') as tf:
        tf.add(source,arcname='EFI')
    print('STEP exporting OpenCore sha256',digest(out))
    run('curl','--fail','-sS','-H','Expect:','--data-binary','@'+str(out),BASE+'/upload-oc')


def main():
    target = layout()
    WORK.mkdir(exist_ok=True)
    mod,pins,seal,payload,kdk=prepare()
    system_files(mod,pins,seal,payload,kdk)
    print('DONE donor and runtime')
    share=staging(payload)
    print('DONE staged kit')
    if sys.argv[1:]==['--install-lab']:
        assemble(share,target)
        print('DONE assembled disk')
        export_boot()
        print('DONE exported boot files')


if __name__=='__main__':
    main()
