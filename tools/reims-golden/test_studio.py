from pathlib import Path
import tomllib
import unittest

import studio


class PromotionTests(unittest.TestCase):
    def test_only_expected_ancestry(self):
        src = Path('lab27/runs/virt8/disk.qcow2').resolve()
        base = Path('lab27/base/disk.qcow2').resolve()
        parent = {'filename': str(base), 'format': 'qcow2', 'virtual-size': 101 * studio.GIB,
                  'format-specific': {'data': {}}}
        layer = dict(parent, filename=str(src)) | {'full-backing-filename': str(base),
                                                  'backing-filename-format': 'qcow2'}
        studio.checked_chain([layer, parent], src, base)
        for item in [{'filename': str(base)}, {'dirty-flag': True}, {'full-backing-filename': str(src)},
                     {'backing-filename-format': 'raw'}, {'virtual-size': 96 * studio.GIB},
                     {'format-specific': {'data': {'data-file': 'external'}}},
                     {'format-specific': {'data': {'corrupt': True}}}]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                studio.checked_chain([layer | item, parent], src, base)
        for chain in [[layer], [layer, parent, parent], [layer, parent | {'backing-filename': 'original'}]]:
            with self.assertRaises(ValueError):
                studio.checked_chain(chain, src, base)

    def test_profile(self):
        text = '''name = "virt8"
cpus = 8
memory_mib = 8192
[audio]
enabled = false
[logs]
enabled = false
[display]
refresh_rate = 60
resolution = "1280x800"
borderless = false
[gpu]
name = "GPU"
'''
        cfg = tomllib.loads(studio.profile(text))
        self.assertEqual(cfg['name'], 'studio27')
        self.assertEqual(cfg['gpu']['name'], 'GPU')
        self.assertNotIn('refresh_rate', cfg['display'])
        for bad in ['virt8', '8192', '1280x800', 'refresh_rate = 60', 'cpus = 8', 'enabled = false']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                studio.profile(text.replace(bad, bad.replace('false', 'true') if 'false' in bad else bad + '1'))


if __name__ == '__main__':
    unittest.main()
