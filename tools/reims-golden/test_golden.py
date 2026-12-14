import io
import hashlib
from pathlib import Path
import plistlib
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import boot
import build
import assets
import builder
import metrics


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
