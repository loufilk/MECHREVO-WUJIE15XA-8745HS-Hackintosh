"""Offline tests. The real DSDT stays on the owner's machine."""
import itertools
import os
import plistlib
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import assets
import board


def fixture():
    specs = board.BASE_PATCHES + board.TPAD_PATCHES + [board.S4_PATCH]
    return b"DSDT" + bytes(32) + b"\0".join(spec[1] for spec in specs)


class ProfileTests(unittest.TestCase):
    def test_publish_retries_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, dest = Path(tmp) / "stage", Path(tmp) / "dist"
            stage.mkdir()
            with patch.object(assets.sys, "platform", "win32"), patch.object(
                Path, "rename", side_effect=[PermissionError(), None]
            ) as rename:
                assets.publish(stage, dest)
                self.assertEqual(rename.call_count, 2)
            dest.mkdir()
            with self.assertRaises(FileExistsError):
                assets.publish(stage, dest)
            self.assertTrue(stage.is_dir())

    def test_all_profiles(self):
        for metal, native, usb_poll, nvme_l1, s4, ethernet in itertools.product([False, True], repeat=6):
            if (s4 or ethernet) and not metal:
                continue
            cfg = board.configure(fixture(), metal=metal, native=native, usb_poll=usb_poll,
                                  nvme_l1=nvme_l1, s4=s4, ethernet=ethernet)
            self.assertEqual(plistlib.loads(plistlib.dumps(cfg)), cfg)
            kexts = [k["BundlePath"] for k in cfg["Kernel"]["Add"]]
            args = cfg["NVRAM"]["Add"][board.APPLE]["boot-args"].split()
            for name in ("AMFIPass.kext", "PhxBringup.kext"):
                self.assertEqual(name in kexts, metal)
            self.assertEqual("amfi=0x80" in args, metal)
            self.assertEqual(any(cfg["NVRAM"]["Add"][board.APPLE]["csr-active-config"]), metal)
            self.assertEqual("dk=0x8001" in args, ethernet)
            self.assertEqual("PhxXhciKick.kext" in kexts, usb_poll)
            self.assertEqual("WujieXhciIntx.kext" in kexts, not usb_poll)
            self.assertEqual("WujieSleepPolicy.kext" in kexts, s4)
            self.assertEqual(cfg["Misc"]["Boot"]["HibernateMode"] == "Auto", s4)
            self.assertEqual("-vi2c-force-polling" in args, not native)
            self.assertEqual(board.TPAD in [a["Path"] for a in cfg["ACPI"]["Add"]], not native)
            props = cfg["DeviceProperties"]["Add"]
            self.assertEqual(props[board.AUDIO]["layout-id"], b"\x15\0\0\0")
            self.assertEqual(board.NVME in props, nvme_l1)
            self.assertFalse(any("Pci(0x1,0x2)" in s for s in props))
            patches = cfg["ACPI"]["Patch"]
            self.assertEqual(len(patches), 2 + 2 * (not native) + s4)
            for p in patches:
                self.assertEqual(len(p["Find"]), len(p["Replace"]))
                self.assertEqual(p["TableSignature"], b"DSDT")
                self.assertEqual(p["Count"], 1)
                self.assertEqual(p["TableLength"], len(fixture()))

    def test_invalid_combinations(self):
        for opts in (dict(s4=True), dict(ethernet=True)):
            with self.assertRaises(ValueError):
                board.configure(fixture(), **opts)

    def test_ambiguous_or_missing_method(self):
        for data in (fixture() * 2, fixture().replace(b"IC1E", b"IC2E"), fixture() + b"XSTA"):
            with self.assertRaises(ValueError):
                board.configure(data)

    def test_wrong_firmware_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "wrong"
            p.write_bytes(fixture())
            with self.assertRaises(ValueError):
                board.firmware(p)
            with self.assertRaises(ValueError):
                assets.verify(p, "0" * 64)

    def test_unpersonalized_source(self):
        cfg = board.configure(fixture())
        generic = cfg["PlatformInfo"]["Generic"]
        self.assertFalse(any(generic[k] for k in ["MLB", "SystemSerialNumber", "SystemUUID"]))
        self.assertFalse(any(generic["ROM"]))

    @unittest.skipUnless(os.getenv("X5_ACPICA"), "set X5_ACPICA to the ACPICA tool directory")
    def test_local_aml(self):
        tools = Path(os.environ["X5_ACPICA"]).resolve()
        suffix = ".exe" if os.name == "nt" else ""
        dsdt = board.firmware(os.getenv("X5_DSDT"))
        config = board.configure(dsdt)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for patch in config["ACPI"]["Patch"]:
                dsdt = dsdt.replace(patch["Find"], patch["Replace"])
            dsdt = bytearray(dsdt)
            dsdt[9] = (dsdt[9] - sum(dsdt)) & 255
            (work / "patched.aml").write_bytes(dsdt)
            # DPMF is external to this DSDT. This declaration is for simulation
            # only and is never copied into the EFI.
            (work / "sim.dsl").write_text(
                'DefinitionBlock ("", "SSDT", 2, "TEST", "SIM", 1) { Name (\\DPMF, One) }\n')
            compiler = tools / ("iasl" + suffix)
            subprocess.run([compiler, "sim.dsl"], cwd=work, check=True, capture_output=True)
            subprocess.run([compiler, "-p", "tp", assets.ROOT / "ACPI-src/SSDT-X5-TPAD.dsl"],
                           cwd=work, check=True, capture_output=True)
            self.assertEqual((work / "tp.aml").read_bytes(), (board.HERE / board.TPAD).read_bytes())
            existing = [assets.ROOT / "EFI/OC/ACPI" / a["Path"] for a in config["ACPI"]["Add"]
                        if a["Path"] not in (board.TPAD, "SSDT-PLUG-ALT.aml")]
            commands = (r"execute \_SB.I2CB.XSTA;execute \_SB.I2CB._STA;"
                        r"execute \_SB.I2CB.TPAD.XSTA;execute \_SB.I2CB.TPAD._STA;"
                        r"osi install Darwin;execute \_SB.I2CB._STA;execute \_SB.I2CB.TPAD._STA;"
                        r"execute \_SB.I2CB.TPAD._DSM (f7 f6 df 3c 67 42 55 45 ad 05 b3 0a 3d 89 38 de) 1 1 0;"
                        r"execute \_SB.I2CB.TPAD._CRS")
            for fill, controller in (("0", 0), ("0xFF", 15)):
                cp = subprocess.run([tools / ("acpiexec" + suffix), "-di", "-dt", "-fv", fill,
                                     "-b", commands, "patched.aml", "tp.aml", "sim.aml", *existing],
                                    cwd=work, capture_output=True, timeout=30, check=True)
                log = (cp.stdout + cp.stderr).decode(errors="replace")
                self.assertNotIn("AE_", log)
                vals = [int(v, 16) for v in re.findall(r"\[Integer\] = ([0-9A-Fa-f]+)", log)]
                self.assertEqual(len(vals), 7)
                self.assertEqual(vals[0], vals[1])
                self.assertEqual(vals[2], vals[3])
                self.assertEqual(vals[4:], [controller, 15, 32])
                self.assertIn("2C 00 5C 5F 53 42 2E 49 32 43 42 00", log)


if __name__ == "__main__":
    unittest.main()
