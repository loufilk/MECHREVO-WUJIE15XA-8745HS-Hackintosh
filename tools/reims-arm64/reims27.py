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
import time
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
PARKED = Path("parked.pid")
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


def verify_cache_command(stock, candidate, mib):
    """Permit just one difference in the generated invocation, including firmware."""
    def body(text):
        return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    check_command(stock)
    check_command(candidate)
    base = "tcg,thread=multi"
    if mib not in (1024, 1536, 2048) or stock.count(base) != 1 or "tb-size=" in stock:
        raise ValueError("Unexpected base accelerator or cache size")
    if body(stock.replace(base, f"{base},tb-size={mib}")) != body(candidate):
        raise ValueError("The alternate controller changed more than the TCG cache")


def cache_controller(ctl, mib):
    tuned = ctl.with_name("reims-ctl-cache.exe")
    stamp = tuned.with_suffix(".sha256")
    if not stamp.is_file() or not tuned.is_file() or (
            fetch.checksum(tuned) != stamp.read_text(encoding="ascii").strip().lower()):
        raise ValueError("Build and verify the local cache controller first")
    args = ("command", NAME, "--headless")
    stock = invoke(ctl, *args, capture=True)
    os.environ["REIMS_CTL_TCG_CACHE_MIB"] = str(mib)
    verify_cache_command(stock, invoke(tuned, *args, capture=True), mib)
    return tuned


def resources(free_disk_gib):
    if shutil.disk_usage(".").free < free_disk_gib * GiB:
        raise OSError(f"Allow {free_disk_gib} GiB free on the VM volume")
    # Check both available physical RAM and commit headroom for the process.
    status = ctypes.create_string_buffer(64)
    ctypes.c_uint32.from_buffer(status).value = len(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(status):
        raise ctypes.WinError()
    extra = max(0, int(os.environ.get("REIMS_CTL_TCG_CACHE_MIB", "1024")) - 1024)
    available = ctypes.c_uint64.from_buffer(status, 16).value
    commit = ctypes.c_uint64.from_buffer(status, 32).value
    if min(available, commit) < 10 * GiB + extra * 2**20:
        raise OSError(f"Allow {10 + extra / 1024:g} GiB free RAM and commit for the VM and host overhead")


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


def pending_eacs():
    markers = [(VM / name).is_file() for name in ("isc.pre-eacs", "aux.pre-eacs")]
    if any(markers) and not all(markers):
        raise ValueError("Incomplete EACS backup. Check restore.log before proceeding.")
    return all(markers)


def start_vm(ctl, first=False, headless=False):
    require_stopped(state(ctl))
    if first != pending_eacs():
        raise ValueError("Check EACS stage. Use first-boot before finish-eacs, start afterwards.")
    flags = ["--headless"] if first or headless else []
    if first:
        flags.append("--extra-args=-no-reboot")
    check_command(invoke(ctl, "command", NAME, *flags, capture=True))
    resources(10)
    invoke(ctl, "start", NAME, *flags)


def bootstrap(ctl, restore):
    """Only automate a fresh VM. Recoveries and repeated EACS stay explicit."""
    if (VM / "logs/qemu.log").exists():
        raise ValueError("Previous boot found. Check status and use the manual steps.")
    start_vm(ctl, first=True)
    row = state(ctl)
    if not row or not row.get("headless") or not row.get("pid") or row["state"] != "running":
        raise ValueError("Could not confirm the initial headless boot")
    pid = row["pid"]
    print("Waiting for initial guest reset. Interrupting this wait leaves QEMU running.", flush=True)
    while row and row["state"] == "running" and row.get("pid") == pid:
        time.sleep(10)
        row = state(ctl)
    require_stopped(row)
    invoke(restore, "finish-eacs", VM.resolve())
    start_vm(ctl, headless=True)
    print("Waiting for guest setup in the background. Use open to connect.")


def manage_pause(row, pause):
    """Only resume pauses requested here for this particular QEMU process."""
    if not row or row["state"] != "running" or not row.get("headless") or not row.get("pid"):
        raise ValueError("Expected a running headless VM")
    import viewer
    display = viewer.Display(NAME)
    status = display.request("query-status")["status"]
    pid = str(row["pid"])
    if pause:
        if pending_eacs() or status != "running":
            raise ValueError("Cannot pause during provisioning or when not running")
        PARKED.write_text(pid, encoding="ascii")
        display.request("stop")
        expected = "paused"
    elif status == "paused" and PARKED.is_file() and PARKED.read_text(encoding="ascii") == pid:
        display.request("cont")
        expected = "running"
    elif status == "running":
        return
    else:
        raise ValueError(f"Not a pause requested by this lab: {status}")
    if display.request("query-status")["status"] != expected:
        raise ValueError(f"QEMU did not report {expected}")
    if not pause:
        PARKED.unlink(missing_ok=True)
    print(f"QEMU {expected}", flush=True)


def open_view(ctl, probe=False):
    """Attach to an existing guest, only cold-start a stopped, initialized VM."""
    row = state(ctl)
    if not probe and row and row["state"] == "stopped":
        start_vm(ctl, headless=True)
        row = state(ctl)
    if not row or row["state"] != "running":
        raise ValueError("Check VM status before opening the display")
    if not row.get("headless"):
        print("The Reims vGPU window is already open. Use it on the Windows taskbar.")
        return
    import viewer
    if PARKED.exists() and not probe:
        manage_pause(row, False)
    viewer.run(NAME, probe=probe)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tcg-cache-mib", type=int, choices=(1024, 1536, 2048),
                        help="Cold start with the locally built Windows ARM64 controller")
    parser.add_argument("--root", type=Path, default=Path(r"D:\Reims-macOS27\work\reims"))
    parser.add_argument("action", choices=["prepare", "download", "create", "first-boot",
                                          "finish-eacs", "start", "status", "stop", "check",
                                          "bootstrap", "start-headless", "view", "open", "probe",
                                          "park", "wake", "check-cache"])
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info < (3, 11):
        parser.error("Requires Windows and Python 3.11+")
    bin_dir = configure(args.root)
    action = args.action
    ctl = bin_dir / "reims-ctl.exe"
    restore = bin_dir / "reims-restore.exe"
    os.environ.pop("REIMS_CTL_TCG_CACHE_MIB", None)
    if action == "check-cache":
        mib = args.tcg_cache_mib or 1536
        cache_controller(ctl, mib)
        print(f"Command parity OK: only the ARM64 TCG cache changes to {mib} MiB. No launch.")
        return
    if args.tcg_cache_mib:
        if action not in ("open", "start-headless"):
            parser.error("--tcg-cache-mib requires open, start-headless or check-cache")
        current = state(ctl)
        if current and current["state"] == "running" and action == "open":
            print("Reconnecting. Cache size cannot change until a cold start.", flush=True)
        else:
            require_stopped(current)
            ctl = cache_controller(ctl, args.tcg_cache_mib)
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
    if action in ("open", "probe"):
        open_view(ctl, probe=action == "probe")
        return
    row = state(ctl)
    if action == "status":
        if row and row.get("headless") and row.get("pid"):
            import viewer
            row["qemu"] = viewer.Display(NAME).request("query-status")["status"]
        print(json.dumps(row, ensure_ascii=False, indent=2))
        return
    if action in ("park", "wake"):
        manage_pause(row, action == "park")
        return
    if action in ("stop", "view"):
        if not row or row["state"] != "running":
            raise ValueError("VM not running")
        if row.get("headless") and PARKED.exists():
            manage_pause(row, False)
        if action == "view":
            invoke(ctl, "view", NAME)
        else:
            invoke(ctl, "stop", NAME, "--timeout", "0")
        return
    require_stopped(row)
    if action == "bootstrap":
        bootstrap(ctl, restore)
        return
    if action == "finish-eacs":
        if not pending_eacs():
            raise ValueError("No pending EACS restore")
        invoke(restore, "finish-eacs", VM.resolve())
        return
    if action == "check":
        check_command(invoke(ctl, "command", NAME, capture=True))
        print("Windows x64 -> ARM64 vmapple, MTTCG, shared RAM, Reims GPU, no hostfwd")
        return
    start_vm(ctl, first=action == "first-boot", headless=action == "start-headless")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
