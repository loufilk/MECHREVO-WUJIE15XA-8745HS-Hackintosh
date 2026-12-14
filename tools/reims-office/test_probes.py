from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import cpuprobe
from build_media import check_macho, build
from va_caps import values


class ProbeTests(unittest.TestCase):
    def test_no_disks_and_no_fallback(self):
        for case in cpuprobe.CASES:
            cmd=cpuprobe.command(Path("bin"),case)
            self.assertEqual(cmd.count("-accel"),1)
            backend=cmd[cmd.index("-accel")+1].split(",")[0]
            self.assertEqual(backend,"whpx" if case=="whpx" else "tcg")
            self.assertEqual(cmd[cmd.index("-nic")+1],"none")
            for forbidden in ("-drive","-blockdev","-hda","-netdev","-usb"):
                self.assertNotIn(forbidden,cmd)

    def test_reject_truncated_image(self):
        with self.assertRaises(ValueError):
            check_macho(b"")
        header=struct.pack("<8I",0xfeedfacf,0x1000007,3,2,1,16,0,0)
        with self.assertRaises(ValueError):
            check_macho(header+struct.pack("<4I",0x1d,16,48,200))
        with self.assertRaises(ValueError):
            check_macho(header+struct.pack("<4I",0x1d,16,48,12)+b"\0"*12)

    def test_driver_count(self):
        def wrong(items,n):
            n._obj.value=len(items)+1
            return 0
        for n in (0,1,4097):
            with self.assertRaises(ValueError):
                values(n,wrong)

    def test_existing_media_never_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            image=base/"test.img"
            image.write_bytes(b"existing")
            for name in ["meeting-signed","metalcheck-signed"]:
                (base/name).write_bytes(b"stub")
            with patch("build_media.check_macho"),self.assertRaises(FileExistsError):
                build(base,image)
            self.assertEqual(image.read_bytes(),b"existing")


if __name__=="__main__":
    unittest.main()
