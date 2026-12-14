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
# These files are byte reproducible across builders. Preserve the upstream
# reference digests even after moving a lock row into the local store.
EXPECTED = {
    'darwin27_kernel':'3c9317518535791503970fbec322b9bba70e91f3a233536205ccd77b047ffc83',
    'tahoe_kmutil':'8117f0996bd735792bac41c5a4233e41d12562a7e81170e5ef81e93a352179f9',
    'tahoe_os_cache_x86_64h':'70f759a58b6ada3ebeef6ab40c22a50100a534d01b67439f4feca18fd1098e8b',
    'tahoe_kc_builder':'a8653d9b46c5fb90bca8625565558406549f3097d171c566ccb23ff0ba3c69ef',
    'tahoe_native_donors':'b29646a7bd3ece9ae72213911848a7012f5eae72fa7e05b1c3454c74619b547b',
    'tahoe_extensions_donors':'e0b2c6cf2180a8614d914114d4413ee4a8e0ebf6b19850a1d01ce922fb0a8595',
    'tahoe_driverkit_donors':'2d8f0993f870a0d6594e1fbd53d8dd045e99911051e79dbf2392614e7764e31f',
    'tahoe_recovery_donors':'7e0517e90b972d1d60267359901092082cf43e53e4e54ac07c27b30fb6e330a8',
}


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
    # The release manifest caches some packages under store/packages,
    # whereas the HAO locks use store/inputs and store/artifacts.
    for key, row in [('psp_2_0_5','psp_2.0.5'), ('python_x86_64','python_x86_64'),
                     ('opencore_1_0_5','opencore_release'), ('virtualsmc_1_3_8','virtualsmc_release'),
                     ('ocbinarydata_hfsplus','ocbinarydata_hfsplus')]:
        obj=tp[key]
        pinned=next(p/row for p in [GOLD,TAHOE,COMMON] if (p/row).is_file())
        sha, rel=pinned.read_text().splitlines()[-1].split()
        dest=PATCH/rel
        require(sha==obj['sha256'] and dest.resolve().is_relative_to(STORE.resolve()), 'lock mismatch '+row)
        if not dest.exists():
            dest.parent.mkdir(parents=True,exist_ok=True)
            run('cp','-c',PATCH/obj['relpath'],dest)
    kdk=STORE/'inputs/kdk-25G342/Kernel_Debug_Kit_26.7.3_build_25G342.dmg'
    fetch(BASE+'/sha256/'+gg['donor_kdk_sha256'],kdk,gg['donor_kdk_sha256'])
    step('assembly inputs')
    mod['stage_ci_ours_artifacts'](PATCH,KIT,COMMON,TAHOE,GOLD)
    def seal(lock,name,path):
        mod['seal_local_lock_row'](PATCH,lock,name,path)
        if name in EXPECTED:
            require((lock/name).read_text().splitlines()[-1].split()[0]==EXPECTED[name],
                    'unexpected output digest for '+name)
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
            extra=['--source',bundle/'out/driverkit','--metadata',bundle/'out/driverkit/metadata.tsv']
        else:
            extra+=['--unpack',bundle,'--map',bundle/'preboot-recovery-map.tsv']
        stage(role,out,lambda:run(*PY,PATCH/'tools/tahoe-donors/make',role,
               '--recipe',bundle/'recipe.json','--output',out,*extra),[out/'payload'])
        seal(GOLD,row,out)
        print('STEP sealed',row,(GOLD/row).read_text().splitlines()[-1].split()[0])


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


def assemble(share, target, job=WORK/'job'):
    require(target==layout(),'disk mapping changed')
    serials=sp.check_output(['ioreg','-lw0','-p','IOService'])
    require(b'GGWORK01' in serials and b'GGTARGET01' in serials,'lab NVMe missing')
    source=share/'assembly-source'
    identity=runpy.run_path(str(source/'golden-image.py'))['disk_identity']
    actual=identity(lambda *a: plistlib.loads(sp.check_output(a)),target)
    require(actual['size']==101*2**30 and not actual['partitions'],'not a blank GGTARGET01')
    require(not job.exists(),'use a new installation job directory')
    ident=WORK/(job.name+'-install-disk.json')
    ident.write_text(json.dumps(actual))
    step('assemble '+target)
    run('/bin/sh',source/'golden-assemble.sh',share,job,
        '--disk',target,'--confirm-disk',target,'--disk-identity',ident,'--no-cryptex-cache',
        env=dict(os.environ,PATH=str(LAB/'bin')+':'+os.environ['PATH']))


def export_boot(job=WORK/'job',offline=False):
    source=job/'work/boot-efi/payload/EFI'
    require((source/'OC/config.plist').is_file(),'no matching OpenCore export')
    out=LAB/'boot.tgz'
    with tarfile.open(out,'w:gz') as tf:
        tf.add(source,arcname='EFI')
    print('STEP exporting OpenCore sha256',digest(out))
    if offline:
        (LAB/'boot.sha256').write_text(digest(out)+'  boot.tgz\n')
        return
    run('curl','--fail','-sS','-H','Expect:','--data-binary','@'+str(out),BASE+'/upload-oc')


def audit_boot():
    """Re-read the installed sources, separately from the producer. No disk writes."""
    from collections import Counter
    base=ART/'tahoe_boot_donors'
    donor=STORE/'inputs/25G342/donor-inputs'
    rows=json.loads((base/'manifest.json').read_text())['entries']
    mapping={}
    for line in (donor/'preboot-recovery-map.tsv').read_text().splitlines():
        vol,rel,size,sha,kind,src=line.split('\t')
        if vol=='preboot' and kind=='matched':
            mapping[rel]=(int(size),sha,src)
    original=plistlib.loads((donor/'zip/AssetData/boot/BuildManifest.plist').read_bytes())
    original['BuildIdentities']=[r for r in original['BuildIdentities']
                                 if r['Info'].get('Variant')!='Customer Software Update']
    folder=base/'payload/preboot'
    seen=set()
    generated=set()
    for row in rows:
        name=row['path']
        file=(folder/name).resolve()
        require(file.is_relative_to(folder.resolve()) and file.is_file() and name not in seen,
                'unexpected preboot path')
        seen.add(name)
        data=file.read_bytes()
        sha=hashlib.sha256(data).hexdigest()
        require(len(data)==row['size'] and sha==row['sha256'],'unexpected file in preboot')
        if 'original_map_path' in row:
            require(mapping['GROUP/'+name]==(len(data),sha,row['mapped_source']),'donor map mismatch')
            src=(donor/row['mapped_source'].split(';')[0]).resolve()
            require(src.is_relative_to(donor.resolve()) and digest(src)==sha,'donor source differs')
        else:
            require(plistlib.loads(data)==original,'changed build manifest')
            generated.add(name)
    require(generated=={'cryptex1/current/BuildManifest.plist','restore/BuildManifest.plist'},
            'unexpected generated files')
    require(len(seen)==134 and seen=={p.relative_to(folder).as_posix() for p in folder.rglob('*')
                                      if p.is_file()},'incomplete boot bundle')
    print('DONE preboot audit',len(seen)-len(generated),'mapped',len(generated),'generated')
    print('STEP boot modes',dict(Counter((r['mode'],r['flags'],tuple(r['xattrs'])) for r in rows)))
    # Compare hashes *in memory*. The filesystem and manifest keep all their
    # original metadata. A root extraction and a user extraction can differ.
    template=[]
    for loc,dirs,files in os.walk(base):
        dirs.sort()
        for name in sorted(files+dirs):
            f=Path(loc)/name
            rel=f.relative_to(base).as_posix()
            if rel=='build.json':
                continue
            mode=f.stat().st_mode & 0o7777
            template.append((rel,mode,'dir' if f.is_dir() else 'file '+digest(f)))
    def model(manifest):
        b=(json.dumps(manifest,indent=2,sort_keys=True)+'\n').encode()
        h=hashlib.sha256()
        for rel,mode,body in template:
            if rel=='manifest.json':
                body='file '+hashlib.sha256(b).hexdigest()
            h.update(f'{rel} {mode:04o} {body}\n'.encode())
        return h.hexdigest()
    current=json.loads((base/'manifest.json').read_text())
    actual=(GOLD/'tahoe_boot_donors').read_text().splitlines()[-1].split()[0]
    require(model(current)==actual,'boot tree changed')
    ref='02a2dd2a6f8d15f2d3bd8b812180e3893e5b224ccdb85230a004f7932932a794'
    if actual!=ref:
        recorded=[tuple(r['xattrs']) for r in current['entries'] if r['xattrs']]
        require(recorded==[('com.apple.rootless',)],'unexpected boot attributes')
        for entry in current['entries']:
            entry['xattrs']={}
        print('STEP reference digest with empty manifest xattrs',model(current)==ref)
        require(model(current)==ref,'unexplained preboot difference')


def check_builder():
    # Use the upstream front door's *read-only* environment check even for a
    # staged kit. Under ordinary macOS the assembly would fail at firmlinks.
    import importlib
    sys.path.insert(0,str(PATCH/'tools/hao/src'))
    try:
        runner=importlib.import_module('builder')
        why=runner.environment_refusal(runner.MAC.SystemHost())
        require(not why,'HAO cannot assemble here: '+str(why))
    finally:
        sys.path.pop(0)
    probe=sp.run([WORK/'staging/share/pristine/fl'],capture_output=True)
    require(probe.returncode==2 and b'usage' in probe.stderr,'HAO firmlink utility cannot start')
    print('STEP HAO build environment checked')


def map_offline_disks():
    """A new boot can reorder NVMe disks. Require both the serial and the exact size."""
    require(sys.platform=='darwin' and os.geteuid()==0 and ROOT.is_mount(),'wrong builder')
    interfaces=sp.check_output(['ifconfig','-l'],text=True).split()
    routes=sp.check_output(['netstat','-rn'],text=True).splitlines()
    check_isolated(interfaces,routes)
    import re
    tree=sp.check_output(['ioreg','-r','-c','IONVMeController','-lw0'],text=True)
    nodes=re.split(r'\+-o IONVMeController\s+<class IONVMeController,',tree)[1:]
    devices=plistlib.loads(sp.check_output(['diskutil','list','-plist','physical']))
    rows=devices['AllDisksAndPartitions']
    require(len(rows)==4,'eject temporary media first')
    current={}
    for serial,size in [('GGWORK01',123),('GGTARGET01',101)]:
        candidates=[r for r in rows if r['Size']==size*2**30]
        require(len(candidates)==1,'missing lab disk')
        name=candidates[0]['DeviceIdentifier']
        matches=[x for x in nodes if '"Serial Number" = "'+serial+'"' in x
                 and '"BSD Name" = "'+name+'"' in x]
        require(len(matches)==1,'NVMe serial mismatch for '+serial)
        current[serial]=name
    for serial,name in current.items():
        print('STEP disk identity',serial,name)
        (LAB/serial).write_text(name)
    return layout()


def check_isolated(interfaces,routes):
    # macOS can list link-local IPv6 routes scoped to each utun even
    # when QEMU has no virtual network adapter and IPv4 has no default.
    import re
    require('lo0' in interfaces and all(re.fullmatch(r'(?:lo|gif|stf|XHC|utun)[0-9]+',i)
            for i in interfaces),'unexpected network adapter')
    for r in routes:
        fields=r.split()
        if fields and fields[0]=='default':
            require(len(fields)>=4 and fields[3] in interfaces and fields[3].startswith('utun')
                    and fields[1]=='fe80::%'+fields[3],'unexpected external route')


def offline():
    share=WORK/'staging/share'
    require((share/'kit.json').is_file() and (WORK/'.ok-staging').is_file(),
            'missing completed installation kit')
    check_builder()
    target=map_offline_disks()
    audit_boot()
    job=WORK/('offline-'+str(time.time_ns()))
    print('STEP offline job',job)
    assemble(share,target,job)
    print('DONE assembled disk')
    export_boot(job,offline=True)
    print('DONE exported boot files')


def main():
    target = layout()
    for tool in ('otool','dyld_info','llvm-objdump'):
        run('xcrun','--find',tool,cwd=LAB)
    WORK.mkdir(exist_ok=True)
    mod,pins,seal,payload,kdk=prepare()
    system_files(mod,pins,seal,payload,kdk)
    print('DONE donor and runtime')
    audit_boot()
    share=staging(payload)
    print('DONE staged kit')
    if sys.argv[1:]==['--install-lab']:
        check_builder()
        assemble(share,target)
        print('DONE assembled disk')
        export_boot()
        print('DONE exported boot files')


if __name__=='__main__':
    if sys.argv[1:]==['--audit-boot']:
        audit_boot()
    elif sys.argv[1:]==['--check-builder']:
        check_builder()
    elif sys.argv[1:]==['--offline']:
        offline()
    else:
        main()
