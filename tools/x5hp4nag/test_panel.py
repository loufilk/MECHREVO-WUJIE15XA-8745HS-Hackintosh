import unittest
from dataclasses import replace
from pathlib import Path
import tempfile
from unittest.mock import Mock
from postinstall import gpu_release_note
from panel import decode_dtd, read_edid
import rdna_replay


def fixture():
    data = bytearray(384)
    data[:12] = bytes.fromhex('00ffffffffffff0009e56c0d')
    data[18:21] = bytes.fromhex('0104b5')
    # Only timings are retained. The identity, dates and size fields are synthetic.
    for i, clock in [(54, 'c0d8'), (72, '606c')]:
        data[i:i+18] = bytes.fromhex(clock + '00a0a04064603020660000000000001a')
    data[126] = 1
    data[127] = -sum(data[:127]) % 256
    data[128] = 0x70
    data[255] = 0x90
    return data


class PanelTests(unittest.TestCase):
    def test_rdna_timing_inputs(self):
        modes = read_edid(fixture())
        self.assertEqual(rdna_replay.arguments(modes), ['277440000', '554880000'])
        for field in [dict(v_total=1648), dict(v_front=3), dict(h_positive=False),
                      dict(pixel_clock_hz=554880001), dict(width=2880)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                rdna_replay.arguments([replace(modes[0], **field), modes[1]])
        for invalid in ([], [modes[0]], [modes[1], modes[1]]):
            with self.assertRaises(ValueError):
                rdna_replay.arguments(invalid)

    def test_reject_different_native_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            target = folder / next(iter(rdna_replay.FILES))
            target.parent.mkdir(parents=True)
            target.write_bytes(b'unexpected source')
            with self.assertRaises(ValueError):
                rdna_replay.prepare(folder, folder / 'destination')
            self.assertFalse((folder / 'destination').exists())

    def test_release_guard(self):
        z = Mock()
        files = {'install.sh': b'local.phxboot.plist', 'gpu/phxboot.sh': b'full.sh',
                 'gpu/full.sh': b'bringup5.sh', 'gpu/bringup5.sh': b'P raw 0x5 0x08000000 0x80 ...'}
        z.read.side_effect = lambda n: files[n.split('/', 1)[1]]
        self.assertIn('TMR', gpu_release_note(z))
        files['gpu/bringup5.sh'] = b'changed'
        with self.assertRaises(ValueError):
            gpu_release_note(z)
        files['gpu/full.sh'] = b'changed'
        with self.assertRaises(ValueError):
            gpu_release_note(z)

    def test_base_and_padding(self):
        data = fixture()
        modes = read_edid(data)
        self.assertEqual(modes, read_edid(data[:256]))
        self.assertEqual([t.refresh_mhz for t in modes], [120000, 60000])
        self.assertEqual([t.pixel_clock_hz for t in modes], [554880000, 277440000])
        for t in modes:
            self.assertEqual((t.h_total, t.v_total, t.h_front, t.h_sync, t.v_front, t.v_sync),
                             (2720, 1700, 48, 32, 6, 6))
            self.assertEqual(t.synthetic_otg(), (2719, 0x00700a70, 32 << 16, 0,
                                                 1699, 0x005e069e, 6 << 16, 1, 1, 0, 0))

    def test_reject_incomplete_or_corrupt(self):
        for i in (0, 8, 18, 20, 54, 72, 126, 127, 129, 255, 256):
            data = fixture()
            data[i] ^= 1
            with self.subTest(byte=i), self.assertRaises(ValueError):
                read_edid(data)
        for n in (0, 127, 128, 255, 257):
            with self.assertRaises(ValueError):
                read_edid(fixture()[:n])

    def test_reject_unrelated_edid_even_with_valid_checksum(self):
        for i in (8, 18, 20, 54 + 2, 54 + 5):
            data = fixture()
            data[i] ^= 0x80
            data[127] = -sum(data[:127]) % 256
            with self.subTest(byte=i), self.assertRaises(ValueError):
                read_edid(data)

    def test_unsupported_dtd(self):
        for offset, replacement in [(17, 0x9a), (17, 0x12), (15, 1), (9, 0), (8, 159), (11, 192)]:
            row = fixture()[54:72]
            row[offset] = replacement
            with self.assertRaises(ValueError):
                decode_dtd(row)
        with self.assertRaises(ValueError):
            decode_dtd(bytes(17))


if __name__ == '__main__':
    unittest.main()
