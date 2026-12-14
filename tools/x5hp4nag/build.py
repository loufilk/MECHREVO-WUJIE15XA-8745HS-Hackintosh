"""Build a private X5HP4NAG EFI. Never mounts or edits a boot partition."""
import argparse
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import assets
import board
from assets import LOCAL, ROOT


def identity(macserial):
    # Both profiles and subsequent rebuilds must use the same identity.
    path = LOCAL / "identity.private.plist"
    if not path.exists():
        output = subprocess.check_output([macserial, "-m", "MacBookPro16,1", "-n", "1"], text=True)
        serial, mlb = map(str.strip, output.split("|"))
        ident = dict(SystemSerialNumber=serial, MLB=mlb, SystemUUID=str(uuid.uuid4()).upper(),
                     ROM=b"\x02" + secrets.token_bytes(5))
        with path.open("xb") as f:
            os.chmod(path, 0o600)
            plistlib.dump(ident, f)
    ident = plistlib.loads(path.read_bytes())
    if (set(ident) != {"SystemSerialNumber", "MLB", "SystemUUID", "ROM"}
            or not re.fullmatch("[A-Z0-9]{12}", ident["SystemSerialNumber"])
            or not re.fullmatch("[A-Z0-9]{17}", ident["MLB"])
            or not isinstance(ident["ROM"], bytes) or len(ident["ROM"]) != 6
            or not uuid.UUID(ident["SystemUUID"]).int):
        raise ValueError("Invalid private identity")
    return ident


def build(args):
    cfg = board.configure(board.firmware(args.dsdt), metal=args.metal, native=args.native,
                          s4=args.s4, usb_poll=args.usb_poll, nvme_l1=args.nvme_l1,
                          ethernet=args.ethernet)
    name = "metal" if args.metal else "install"
    for flag in ("native", "s4", "usb_poll", "nvme_l1", "ethernet"):
        if getattr(args, flag):
            name += "-" + flag.replace("_", "-")
    target = LOCAL / name
    if target.exists():
        raise FileExistsError(f"Move the previous build before rebuilding: {target}")
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
        work = Path(tmp)
        validator, macserial = assets.tools(work, args.offline)
        cfg["PlatformInfo"]["Generic"].update(identity(macserial))
        dist = work / name
        efi = dist / "EFI"
        oc = efi / "OC"
        shutil.copytree(ROOT / "EFI", efi, ignore=shutil.ignore_patterns("Kexts", "Tools", "Resources"))
        if not args.native:
            shutil.copyfile(board.HERE / board.TPAD, oc / "ACPI" / board.TPAD)
        bundles = {k["BundlePath"].split("/")[0] for k in cfg["Kernel"]["Add"]}
        for bundle in sorted(bundles):
            dest = oc / "Kexts"
            if bundle.removesuffix(".kext") in assets.ASSETS:
                assets.install_kext(bundle.removesuffix(".kext"), dest, args.offline)
            else:
                shutil.copytree(ROOT / "EFI/OC/Kexts" / bundle, dest / bundle)
        plist = oc / "config.plist"
        plist.write_bytes(plistlib.dumps(cfg, sort_keys=False))
        board.check_tree(efi, plistlib.loads(plist.read_bytes()))
        subprocess.run([validator, plist], check=True)
        assets.publish(dist, target)
    print(f"Built {target} (private, static validation only)")
    if args.metal:
        print("Experimental. Reduces SIP/AMFI protections. Requires nullarc in macOS.")
    if args.s4:
        print("Requires the 15XA patched GPU stack, wake service and S4 setup. Do not test S3.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsdt", type=Path, help="original DSDT.aml, otherwise read from Windows")
    parser.add_argument("--offline", action="store_true", help="only use verified .local/cache files")
    parser.add_argument("--native", action="store_true", help="use firmware touchpad status and interrupts")
    parser.add_argument("--usb-poll", action="store_true", help="old xHCI polling fallback, no INTx switch")
    parser.add_argument("--nvme-l1", action="store_true", help="opt into ASPM L1 for GPP8 only")
    parser.add_argument("--metal", action="store_true", help="post-install only; lowers SIP and AMFI protections")
    parser.add_argument("--ethernet", action="store_true", help="YT6801 DEXT fallback, requires --metal")
    parser.add_argument("--s4", action="store_true", help="advanced: requires --metal and patched nullarc/S4 services")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError, KeyError) as exc:
        parser.exit(1, f"Build stopped: {exc}\n")


if __name__ == "__main__":
    main()
