"""Isolated Reims ARM64 lab for Windows x64 + Radeon 780M. Python 3.11+."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request
from zipfile import ZipFile

import fetch

VERSION = "2026-12-12.d06718d"
KIT = f"reims-vgpu-{VERSION}-windows-x86_64"
RELEASE = f"https://github.com/steelbrain/reims-vgpu/releases/download/nightly-{VERSION}/{KIT}.zip"
RELEASE_SHA = "b5381891e1eabeddbd09367d8224cc774a2c48e36eee190a3447608c37144b24"
AMBROSIA = "https://github.com/steelbrain/ambrosia/releases/download/v0.1.3/ambrosia-0.1.3.zip"
AMBROSIA_SHA = "72e5d354e295e86652b7bdd799b389625aa6e3fdbf704fd43cf4d2dd4865ef55"
FIRMWARE_SHA = "617ac54c841c8f2a7342ae064d58c9b9f306fba89760dabb39cd1b8ce775985b"
FIRMWARE = Path("data/ambrosia/ambrosia-0.1.3.bin")
NAME = "arm27"
VM = Path("vm")
GiB = 1024**3


def archive(path, url, expected):
    if not path.exists():
        temp = path.with_suffix(".download")
        with urllib.request.urlopen(url, timeout=90) as r, temp.open("wb") as out:
            shutil.copyfileobj(r, out)
        if fetch.checksum(temp) != expected:
            raise ValueError(f"SHA-256 mismatch for {url}")
        temp.rename(path)
    elif fetch.checksum(path) != expected:
        raise ValueError(f"SHA-256 mismatch for {path}")


def prepare():
    archive(Path("release.zip"), RELEASE, RELEASE_SHA)
    archive(Path("ambrosia.zip"), AMBROSIA, AMBROSIA_SHA)
    if not (Path("chain") / KIT).exists():
        stage = Path("extracting")
        stage.mkdir()
        with ZipFile("release.zip") as z:
            for name in z.namelist():
                if not (stage / name).resolve().is_relative_to((stage / KIT).resolve()):
                    raise ValueError("Unexpected archive path")
            z.extractall(stage)
        Path("chain").mkdir(exist_ok=True)
        (stage / KIT).rename(Path("chain") / KIT)
        stage.rmdir()
    if not FIRMWARE.exists():
        FIRMWARE.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile("ambrosia.zip") as z, FIRMWARE.open("xb") as out:
            out.write(z.read("ambrosia-0.1.3/ambrosia.bin"))
    if fetch.checksum(FIRMWARE) != FIRMWARE_SHA:
        raise ValueError("Ambrosia integrity check failed")


def configure(root):
    root = root.resolve()
    if root.drive.upper() == "C:":
        raise ValueError("Choose a data drive for --root, e.g. D:\\Reims-macOS27\\work\\reims")
    root.mkdir(parents=True, exist_ok=True)
    os.chdir(root)
    kit = root / "chain" / KIT
    (root / "tmp").mkdir(exist_ok=True)
    paths = {
        "REIMS_CTL_CONFIG_DIR": root / "conf", "REIMS_CTL_DATA_DIR": root / "data",
        "XDG_CACHE_HOME": root / "cache", "TMP": root / "tmp", "TEMP": root / "tmp",
        "REIMS_CTL_QEMU": kit / "qemu/bin/qemu-system-aarch64.exe",
    }
    os.environ.update({k: str(v) for k, v in paths.items()})
    os.environ["PATH"] = os.pathsep.join([str(kit / "bin"), str(kit / "qemu/bin"), os.environ["PATH"]])
    return kit / "bin"


def invoke(exe, *args, capture=False):
    proc = subprocess.run([exe, *args], check=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE if capture else None)
    return proc.stdout


def state(ctl):
    rows = json.loads(invoke(ctl, "list", "--json", capture=True))
    row = next((entry for entry in rows if entry["name"] == NAME), None)
    if row and Path(row["dir"]).resolve() != VM.resolve():
        raise ValueError("VM registry points outside this lab")
    return row


def require_stopped(row):
    if not row or row["state"] != "stopped" or row.get("pid") is not None:
        raise ValueError("Expected an existing, stopped VM. Check status first.")


def check_command(command):
    required = ["qemu-system-aarch64.exe", "tcg,thread=multi", "vmapple,uuid=",
                "reims-graphics-pci", "memory-backend-ram", "share=on"]
    for flag in required:
        if flag not in command:
            raise ValueError(f"Missing QEMU setting: {flag}")
    if "hostfwd=" in command or "qemu-system-x86_64.exe" in command:
        raise ValueError("Unexpected SSH/port forwarding or guest architecture")


def resources(free_disk_gib):
    if shutil.disk_usage(".").free < free_disk_gib * GiB:
        raise OSError(f"Allow {free_disk_gib} GiB free on the VM volume")
    # MEMORYSTATUSEX, with ullAvailPhys at byte offset 16.
    status = ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(status).value = len(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(status):
        raise ctypes.WinError()
    if ctypes.c_uint64.from_buffer(status, 16).value < 10 * GiB:
        raise OSError("Free 10 GiB RAM for the 8 GiB guest and host overhead")


def create(ctl, restore):
    if VM.exists() or state(ctl):
        raise ValueError("VM already exists. Refusing to overwrite it.")
    resources(65)
    if fetch.checksum(fetch.DEST) != fetch.SHA:
        raise ValueError("IPSW integrity check failed")
    if "27.2.1 (26B131)" not in invoke(restore, "inspect", fetch.DEST, capture=True):
        raise ValueError("Unexpected macOS build")
    gpus = invoke(ctl, "gpus", capture=True)
    match = re.search(r"^\s*(\d+)\..*780M.*\[1002:1900\]", gpus, re.M | re.I)
    if not match:
        raise ValueError("Expected AMD 780M [1002:1900]. Check reims-ctl gpus.")
    invoke(ctl, "create", NAME, "--dir", VM.resolve(), "--ipsw", fetch.DEST.resolve(),
           "--cpus", "4", "--memory", "8G", "--disk-size", "64G", "--gpu", match[1],
           "--resolution", "1280x800", "--refresh-rate", "60", "--logs", "true",
           "--network", "true", "--ssh-port", "0", "--audio", "false")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(r"D:\Reims-macOS27\work\reims"))
    parser.add_argument("action", choices=["prepare", "download", "create", "first-boot",
                                          "finish-eacs", "start", "status", "stop", "check"])
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info < (3, 11):
        parser.error("Requires Windows and Python 3.11+")
    bin_dir = configure(args.root)
    action = args.action
    ctl = bin_dir / "reims-ctl.exe"
    restore = bin_dir / "reims-restore.exe"
    if action == "download":
        fetch.download()
        return
    if action == "prepare":
        prepare()
        invoke(ctl, "--version")
        invoke(ctl, "gpus")
        return
    if action == "create":
        create(ctl, restore)
        return
    row = state(ctl)
    if action == "status":
        print(json.dumps(row, ensure_ascii=False, indent=2))
        return
    if action == "stop":
        if not row or row["state"] != "running":
            raise ValueError("VM not running")
        invoke(ctl, "stop", NAME, "--timeout", "0")
        return
    require_stopped(row)
    initial = (VM / "isc.pre-eacs").is_file() and (VM / "aux.pre-eacs").is_file()
    if action == "finish-eacs":
        if not initial:
            raise ValueError("No pending EACS restore")
        invoke(restore, "finish-eacs", VM.resolve())
        return
    if action == "first-boot" and not initial:
        raise ValueError("No pending EACS. Use start.")
    if action == "start" and initial:
        raise ValueError("Pending EACS. Run first-boot or finish-eacs first.")
    flags = ["--headless", "--extra-args=-no-reboot"] if action == "first-boot" else []
    command = invoke(ctl, "command", NAME, *flags, capture=True)
    check_command(command)
    if action == "check":
        print("Windows x64 -> ARM64 vmapple, MTTCG, shared RAM, Reims GPU, no hostfwd")
        return
    resources(10)
    invoke(ctl, "start", NAME, *flags)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
