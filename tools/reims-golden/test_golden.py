import io
import hashlib
from pathlib import Path
import plistlib
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

import boot
import build
import assets
import builder
import metrics
import receive


def fixture():
    files = {boot.CFG: plistlib.dumps({
        'Kernel': {'Add': [{'BundlePath': k, 'Enabled': True} for k in boot.HAO],
                   'Patch': [{'Enabled': True, 'Comment': 'fixture'}]},
        'UEFI': {'Drivers': ['fixture']},
        'PlatformInfo': {'Generic': {'SystemProductName': 'iMac20,1'}},
    }), '/EFI/BOOT/BOOTx64.efi': b'fixture'}
    rows = [dict(BundlePath=k, ExecutablePath='Contents/MacOS/fake',
                 PlistPath='Contents/Info.plist', Enabled=True) for k in boot.GFX]
    drivers = {'/EFI/OC/Kexts/' + r['BundlePath'] + '/' + r[key]: b'fixture'
               for r in rows for key in ['ExecutablePath', 'PlistPath']}
    return files, {'Kernel': {'Add': rows}}, drivers


class GoldenTests(unittest.TestCase):
    def test_standalone_only(self):
        disk = {'format': 'qcow2', 'virtual-size': 101*2**30}
        builder.check_image(disk, 101)
        for change in [{'format': 'raw'}, {'virtual-size': 96*2**30},
                       {'backing-filename': 'x'}, {'format-specific': {'data': {'data-file': 'x'}}}]:
            with self.assertRaises(ValueError):
                builder.check_image(disk|change, 101)

    def test_metrics_do_not_copy_other_log_data(self):
        lines = ["qemu --private-example", "reims-vgpu: rt-diag user-message: private-example",
                 "reims-vgpu: rt-diag consumer allocations: 4 calls, 32.000 ms in all, "
                 "longest 21.000 ms; block-maker waits 0, longest 0.000 ms"]
        result = metrics.parse(lines)
        self.assertNotIn('private-example', str(result))
        self.assertEqual(result['allocations'][0]['allocation_max_ms'], 21)

    def test_metrics_site(self):
        line = ('reims-vgpu: rt-diag allocation sites, longest call first: private-take '
                '4 calls 151191552 bytes longest 30.015 ms of 66387968 bytes, takes ahead 3')
        rows = metrics.parse([line, line.replace('private-take', 'unknown-site')])
        self.assertEqual(rows['allocation_site'], [dict(allocation_site='private-take',
            site_calls=4, longest_ms=30.015, size_bytes=66387968)])

    def test_driverkit_and_pins(self):
        self.assertEqual(len(build.EXPECTED), 8)
        for h in build.EXPECTED.values():
            self.assertRegex(h, '^[0-9a-f]{64}$')

    def test_merge_keeps_hao(self):
        files, cfg, drivers = fixture()
        expected = plistlib.loads(files[boot.CFG])
        expected['Kernel']['Add'].extend(cfg['Kernel']['Add'])
        merged = boot.merge(files, cfg, drivers)
        self.assertEqual(plistlib.loads(merged[boot.CFG]), expected)
        with self.assertRaises(ValueError):
            boot.merge(merged, cfg, drivers)

    def test_picker_changes_only_timeout(self):
        files,cfg,_ = fixture()
        config = plistlib.loads(files[boot.CFG])
        config['Misc'] = {'Boot':{'Timeout':15,'ShowPicker':True}}
        files[boot.CFG] = plistlib.dumps(config)
        before = files.copy()
        result = boot.configure_picker(files,3)
        self.assertEqual(files,before)
        config['Misc']['Boot']['Timeout'] = 3
        self.assertEqual(plistlib.loads(result[boot.CFG]),config)
        for seconds in (True,0,16):
            with self.assertRaises(ValueError):
                boot.configure_picker(files,seconds)
        with self.assertRaises(ValueError):
            boot.configure_picker(result,2)

    def test_refuse_incomplete(self):
        files, cfg, drivers = fixture()
        drivers.popitem()
        with self.assertRaises(ValueError):
            boot.merge(files, cfg, drivers)
        files, cfg, drivers = fixture()
        data = plistlib.loads(files[boot.CFG])
        data['Kernel']['Add'].pop()
        files[boot.CFG] = plistlib.dumps(data)
        with self.assertRaises(ValueError):
            boot.merge(files, cfg, drivers)

    def test_wrong_bundle_and_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td)/'test.tgz'
            with tarfile.open(src, 'w:gz') as tf:
                row = tarfile.TarInfo('EFI/../x')
                row.size = 1
                tf.addfile(row, io.BytesIO(b'x'))
            with self.assertRaisesRegex(ValueError, 'Wrong boot'):
                boot.read_bundle(src, 'invalid')
            with self.assertRaisesRegex(ValueError, 'path'):
                boot.read_bundle(src, hashlib.sha256(src.read_bytes()).hexdigest())

    def test_reject_wrong_media(self):
        with tempfile.TemporaryDirectory() as td, patch.object(build, 'LAB', Path(td)):
            (Path(td)/'GGTARGET01').write_text('disk3')
            sample = dict(WholeDisk=True, TotalSize=101*2**30, Internal=True, MediaName='QEMU NVMe Ctrl')
            for changes in [{}, {'Internal': False}, {'TotalSize': 96*2**30},
                            {'MediaName': 'SSD'}, {'WholeDisk': False}]:
                with patch.object(build.sp, 'check_output', return_value=plistlib.dumps(sample|changes)):
                    if changes:
                        with self.assertRaises(RuntimeError):
                            build.checked_disk('GGTARGET01', 101)
                    else:
                        self.assertEqual(build.checked_disk('GGTARGET01', 101), 'disk3')

    def test_offline_routes(self):
        scoped = 'default fe80::%utun1 UGcIg utun1'
        build.check_isolated(['lo0','gif0','utun1'],[scoped])
        for interfaces, routes in [([], []), (['lo0','en0'], []), (['lo0'], [scoped]),
                                   (['lo0','utun1'], ['default 10.0.2.2 UGScg utun1'])]:
            with self.assertRaises(RuntimeError):
                build.check_isolated(interfaces, routes)

    def test_reordered_nvme_ids(self):
        disks = [dict(DeviceIdentifier='disk'+str(i), Size=int(size*2**30))
                 for i,size in enumerate([101,123,96,0.125])]
        tree = ''.join('+-o IONVMeController <class IONVMeController,\n'
                       f'"Serial Number" = "{serial}"\n"BSD Name" = "disk{i}"\n'
                       for i,serial in enumerate(['GGTARGET01','GGWORK01']))
        def probe(args, **kwargs):
            return {'ifconfig':'lo0 utun0', 'netstat':'', 'ioreg':tree,
                    'diskutil':plistlib.dumps({'AllDisksAndPartitions':disks})}[args[0]]
        with tempfile.TemporaryDirectory() as td, patch.object(build, 'LAB', Path(td)), \
                patch.object(build, 'ROOT') as volume, patch.object(build.sys,'platform','darwin'), \
                patch.object(build.os,'geteuid',create=True,return_value=0), \
                patch.object(build.sp, 'check_output',side_effect=probe), \
                patch.object(build, 'layout',return_value='disk0') as layout:
            volume.is_mount.return_value = True
            self.assertEqual(build.map_offline_disks(),'disk0')
            self.assertEqual((Path(td)/'GGWORK01').read_text(),'disk1')
            tree = tree.replace('disk0','disk2')
            with self.assertRaisesRegex(RuntimeError, 'serial mismatch'):
                build.map_offline_disks()
            disks.append(dict(DeviceIdentifier='disk4',Size=96*2**20))
            with self.assertRaisesRegex(RuntimeError, 'eject'):
                build.map_offline_disks()
            layout.assert_called_once()

    def test_export_without_http(self):
        with tempfile.TemporaryDirectory() as td, patch.object(build, 'LAB', Path(td)), \
                patch.object(build,'run') as run:
            cfg = Path(td)/'work/boot-efi/payload/EFI/OC/config.plist'
            cfg.parent.mkdir(parents=True)
            cfg.write_bytes(b'fixture')
            build.export_boot(Path(td),offline=True)
            self.assertEqual((Path(td)/'boot.sha256').read_text(),
                             build.digest(Path(td)/'boot.tgz')+'  boot.tgz\n')
            run.assert_not_called()

    def test_repeatable_offline_transfer(self):
        fs = Mock()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as archive:
            for name,data in fixture()[0].items():
                info = tarfile.TarInfo(name.lstrip('/'))
                info.size = len(data)
                archive.addfile(info,io.BytesIO(data))
        digest = hashlib.sha256(buf.getvalue()).hexdigest()
        files = {'boot.sha256':digest.encode()+b'  boot.tgz\n','boot.tgz':buf.getvalue()}
        files['BOOT.TGZ'] = files.pop('boot.tgz')
        fs.listdir.side_effect = lambda path:list(files)
        fs.getsize.side_effect = lambda name:len(files[name])
        fs.readbytes.side_effect = files.__getitem__
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaisesRegex(ValueError,'Wrong transfer'):
                receive.extract(fs,'0'*64,root)
            dest = receive.extract(fs,digest,root)
            self.assertEqual(dest.read_bytes(),buf.getvalue())
            files['boot.tgz'] = files['BOOT.TGZ']
            with self.assertRaisesRegex(ValueError,'ambiguous'):
                receive.extract(fs,digest,root)
            del files['boot.tgz']
            files['BOOT.TGZ'] += b'damage'
            with self.assertRaisesRegex(ValueError,'digest check'):
                receive.extract(fs,digest,root)
            self.assertEqual(list(root.iterdir()),[dest])

    def test_asset_inputs(self):
        for key, url in [('foo', 'https://example.invalid'), ('0'*64, 'http://example.invalid')]:
            with self.assertRaises(ValueError):
                assets.fetch(Path.cwd(), 'fixture', url, key)

    def test_checkpoint_retries(self):
        with tempfile.TemporaryDirectory() as td, patch.object(build, 'WORK', Path(td)), patch.object(build, 'step'):
            dest = Path(td)/'test'
            def make():
                dest.mkdir()
                (dest/'entry').touch()
            def run():
                build.stage('x', dest, make, [dest/'entry'])
            run()
            run()
            self.assertEqual(len(list(Path(td).glob('test.failed*'))), 0)
            (dest/'entry').unlink()
            run()
            self.assertEqual(len(list(Path(td).glob('test.failed*'))), 1)


if __name__ == '__main__':
    unittest.main()
