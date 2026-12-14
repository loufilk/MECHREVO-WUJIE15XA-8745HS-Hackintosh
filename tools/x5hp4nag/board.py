"""OpenCore profile for the measured H 255 board. No firmware writes."""
import hashlib
import plistlib
import struct
import sys
from pathlib import Path

from assets import ROOT, verify

HERE = Path(__file__).resolve().parent
BOARD = "WUJIE Series-X5HP4NAG"
BIOS = "N.1.08MRO14"
DSDT_SHA = "1ef02bc67167daaceedf7f2bf142a828bdbeb7601aab0d47e341dbc79207179a"
TPAD_SHA = "b22454166af67e99f98ee087d4ec2e1dd3b5eec4356744f11fdaed310a613364"
APPLE = "7C436110-AB2A-4BBB-A880-FE41995C9F82"
OC = "4D1FDA02-38C7-4A6A-9CC6-4BCCA8B30102"
AUDIO = "PciRoot(0x0)/Pci(0x8,0x1)/Pci(0x0,0x6)"
NVME = "PciRoot(0x0)/Pci(0x2,0x4)"
TPAD = "SSDT-X5-TPAD.aml"

# Include the method header and distinguishing AML operands. Never rename
# every _STA or use a patch for the unrelated 14X's I2CD.TPD0.
BASE_PATCHES = [
    ("BAT0 battery info", b"\x14\x4c\x1c_BIF\x00\x08PAK0", b"_BIF", b"XBIF"),
    ("AC0 power status", b"\x14\x49\x0a_PSR\x00\x5b\x23MUEX", b"_PSR", b"XPSR"),
]
TPAD_PATCHES = [
    ("I2CB controller status", b"\x14\x21_STA\x00\xa0\x16\x92\x95TSOS\x0ap\xa0\x0a\x93IC1E", b"_STA", b"XSTA"),
    ("UNIW0001 touchpad status", b"\x14\x38_STA\x00\xa0\x13\x92\x93^^^.PCI0OTPM", b"_STA", b"XSTA"),
]
S4_PATCH = ("S4 policy only", b"\x08XS3_\x12\x07\x04\x0a\x03\x00\x00\x00\x08_S4_", b"XS3_", b"_S3_")


def firmware(path=None):
    if path:
        data = Path(path).read_bytes()
    else:
        if sys.platform != "win32":
            raise ValueError("Supply a local --dsdt file outside Windows")
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            for field, expected in (("BaseBoardProduct", BOARD), ("BIOSVersion", BIOS)):
                if winreg.QueryValueEx(key, field)[0] != expected:
                    raise ValueError(f"Unsupported {field}; expected {expected}")
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\ACPI\DSDT\ALASKA\A_M_I_\01072009") as key:
            data = winreg.QueryValueEx(key, "00000000")[0]
    if (data[:4] != b"DSDT" or sum(data) % 256
            or hashlib.sha256(data).hexdigest() != DSDT_SHA):
        raise ValueError("Unrecognized DSDT. Re-check ACPI methods and EC offsets before porting.")
    return data


def patches(dsdt, polling, s4):
    specs = BASE_PATCHES + (TPAD_PATCHES if polling else []) + ([S4_PATCH] if s4 else [])
    result = []
    for comment, find, old, new in specs:
        if dsdt.count(find) != 1 or find.count(old) != 1 or new in dsdt:
            raise ValueError(f"Unsafe rename: {comment}")
        result.append(dict(Base="", BaseSkip=0, Comment=comment, Count=1, Enabled=True,
                           Find=find, Limit=0, Mask=b"", OemTableId=dsdt[16:24],
                           Replace=find.replace(old, new), ReplaceMask=b"", Skip=0,
                           TableLength=len(dsdt), TableSignature=b"DSDT"))
    return result


def configure(dsdt, *, metal=False, native=False, s4=False, usb_poll=False, nvme_l1=False,
              ethernet=False):
    if s4 and not metal:
        raise ValueError("S4 requires the separately patched nullarc setup")
    if ethernet and not metal:
        raise ValueError("The YT6801 DriverKit fallback is only for the post-install profile")
    cfg = plistlib.loads((ROOT / "EFI/OC/config.plist").read_bytes())
    acpi = cfg["ACPI"]
    acpi["Patch"] = patches(dsdt, not native, s4)
    if not native:
        verify(HERE / TPAD, TPAD_SHA)
        acpi["Add"].append(dict(Comment="X5HP4NAG I2CB TPAD", Enabled=True, Path=TPAD))

    # No ASPM writes to the upstream machine's second SSD. The local PC41Q
    # is on GPP8; keep its firmware policy unless explicitly requested.
    props = {AUDIO: {"layout-id": struct.pack("<I", 21)}}
    if nvme_l1:
        for port in (NVME, NVME + "/Pci(0x0,0x0)"):
            props[port] = {"pci-aspm-default": struct.pack("<I", 2)}
    cfg["DeviceProperties"]["Add"] = props
    cfg["Misc"]["Boot"].update(HibernateMode="Auto" if s4 else "None",
                               HibernateSkipsPicker=False, Timeout=10)
    cfg["Misc"]["Security"]["AllowSetDefault"] = False
    for driver in cfg["UEFI"]["Drivers"]:
        if driver["Path"] == "ResetNvramEntry.efi":
            driver["Enabled"] = False

    kexts = cfg["Kernel"]["Add"]
    excluded = {"WujieXhciIntx.kext" if usb_poll else "PhxXhciKick.kext"}
    if not s4:
        excluded.add("WujieSleepPolicy.kext")
    if not metal:
        excluded.update(("PhxBringup.kext", "AMFIPass.kext"))
    cfg["Kernel"]["Add"] = [k for k in kexts if k["Enabled"] and k["BundlePath"] not in excluded]
    for k in cfg["Kernel"]["Add"]:
        k["Comment"] = k["Comment"].removeprefix("DOWNLOAD SEPARATELY (see README) - ")

    nv = cfg["NVRAM"]["Add"]
    nv[OC]["revcpuname"] = "AMD Ryzen 7 H 255"
    args = ["keepsyms=1", "ryzenidle=1", "alcid=21"]
    args.append("phxkick=2000" if usb_poll else "wujiexhci=1")
    if not native:
        args.append("-vi2c-force-polling")
    if ethernet:
        args.append("dk=0x8001")
    if metal:
        # Required by the 0.4.0-alpha install guide. External outputs and
        # GFXOFF from the 15XA fork are deliberately not enabled here.
        args.extend(["phxdebug=1", "-amfipassbeta", "amfi=0x80", "amfi_get_out_of_my_way=0x1"])
    else:
        args.append("-v")
    nv[APPLE]["boot-args"] = " ".join(args)
    nv[APPLE]["csr-active-config"] = bytes.fromhex("7f080000" if metal else "00000000")
    return cfg


def check_tree(efi, cfg):
    oc = efi / "OC"
    files = [efi / "BOOT/BOOTx64.efi", oc / "OpenCore.efi"]
    files += [oc / "Drivers" / a["Path"] for a in cfg["UEFI"]["Drivers"] if a["Enabled"]]
    for item in cfg["ACPI"]["Add"]:
        if item["Enabled"]:
            data = (oc / "ACPI" / item["Path"]).read_bytes()
            if (data[:4] != b"SSDT" or sum(data) % 256
                    or int.from_bytes(data[4:8], "little") != len(data)):
                raise ValueError(f"Invalid ACPI table: {item['Path']}")
    enabled = {}
    for k in cfg["Kernel"]["Add"]:
        path = k["BundlePath"]
        bundle = oc / "Kexts" / path
        info = plistlib.loads((bundle / k["PlistPath"]).read_bytes())
        if path in enabled or info.get("CFBundleExecutable", "") != k["ExecutablePath"].split("/")[-1]:
            raise ValueError(f"Duplicate kext or wrong executable: {path}")
        enabled[path] = info.get("IOKitPersonalities", {})
        if k["ExecutablePath"]:
            files.append(bundle / k["ExecutablePath"])
    for path in files:
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty: {path}")
    names = list(enabled)
    if not names.index("Lilu.kext") < names.index("AppleALC.kext") < names.index("SimpleHDA.kext"):
        raise ValueError("Invalid audio plugin order")
    if not any("0x792214c3" in p.get("IOPCIMatch", "").lower().split()
               for p in enabled["AirportMtkWlan.kext"].values()):
        raise ValueError("MT7922 ID missing")
    if not any((p.get("idVendor"), p.get("idProduct")) == (0x13D3, 0x3585)
               for p in enabled["SimpleMtkBtFw.kext"].values()):
        raise ValueError("Bluetooth ID missing")
    if "PhxBringup.kext" in enabled and not any("0x19001002" in p.get("IOPCIMatch", "").lower().split()
                                               for p in enabled["PhxBringup.kext"].values()):
        raise ValueError("Radeon 780M ID missing")
    cores = [p for p in cfg["Kernel"]["Patch"] if p["Enabled"] and "cpuid_cores_per_package" in p["Comment"]]
    if len(cores) != 4 or any(p["Replace"][1:5] != struct.pack("<I", 8) for p in cores):
        raise ValueError("AMD core patches must target 8 physical cores")
