"""Host-side controller for an installed, local Tahoe/WHPX lab. Python 3.11+."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import tomllib

NAME = "office26"
LABS = {"office": NAME, "golden": "golden27", "studio": "studio27"}
STUDIO_CPU = "+ssse3,+sse4.2,+popcnt,+avx,+aes,+xsave,+xsaveopt,check,x-avx512-xstate=off"
IMG_SHA = '6af1800c6719cd3237d8f65dc90aed60e7869d63f819ef8659bf75b3a742a346'
KIT = "reims-vgpu-2026-12-12.d06718d-windows-x86_64"
QEMU = "qemu/bin/qemu-system-x86_64.exe"
CTL = "bin/reims-ctl.exe"
HASHES = {
    CTL: "3ab3d68dfca50379c5e0e686696754c6ec6289a8f2e99c9f82e140bf023712d6",
    QEMU: "aa5b6bae4e9a8584b68c85554fb1d66f496bb8c111078dd2c51d684d634015f8",
}
# The local build with only the opt-in 780M H.264 change. No patched disk
# driver or headless refresh experiments in the installed engine.
STUDIO_HASHES = {
    QEMU: "e3f88df648a521ad2be89414a05e18bd46a32c6b4787e90aacb3073ded3a1f0c",
    "qemu/bin/reims-vgpu-compile.exe": "a8d54d27b0f05167b94800d8625f9eab38423a3c5a6b47f3d9fe9acde60eee7c",
}
MIB = 1024**2
TOOL = Path(__file__).resolve().parent
# Keep the upstream q35 output slots. No capture device or physical USB forwarding.
PLAYBACK = ("-audiodev dsound,id=snd0,in.voices=0 "
            "-device virtio-sound-pci,id=audio,audiodev=snd0,addr=0x7,streams=1,input-streams=0 "
            "-device ich9-intel-hda,id=hda,addr=0x1b "
            "-device hda-output,bus=hda.0,audiodev=snd0")


def local(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path leaves the lab: {relative}")
    return path


def verify_files(root, pins):
    for binary, digest in pins.items():
        with local(root, binary).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected build: {binary}")


def paths(work, lab="office", *, video=False):
    work = work.resolve(strict=True)
    if not re.fullmatch(r"[D-Zd-z]:", work.drive):
        raise ValueError("Use a local data drive, e.g. D:")
    if lab not in LABS or (video and lab != "studio"):
        raise ValueError("Unexpected lab")
    root = local(work, lab)
    kit = local(work, "reims/chain/" + KIT)
    verify_files(kit, HASHES)
    env = os.environ.copy()
    for k in list(env):
        if k.startswith(("REIMS_CTL_", "REIMS_LAB_")) or (
                lab == "studio" and k.startswith(("REIMS_VGPU_", "M2V_", "LIBVA_"))):
            del env[k]
    for key, rel in {"REIMS_CTL_CONFIG_DIR": "conf", "REIMS_CTL_DATA_DIR": "data",
                     "XDG_CACHE_HOME": "cache", "TEMP": "tmp", "TMP": "tmp"}.items():
        env[key] = str(local(root, rel))
    engine = kit
    if video:
        from va_caps import STUDIO_DLLS
        engine = local(root, "chain")
        verify_files(engine, STUDIO_HASHES)
        verify_files(local(engine, "qemu/bin"), STUDIO_DLLS)
        env["LIBVA_DRIVER_NAME"] = "vaon12"
        env["LIBVA_DRIVERS_PATH"] = str(local(engine, "qemu/bin"))
        env["REIMS_LAB_780M_H264"] = "1"
    env["REIMS_CTL_QEMU"] = str(engine/QEMU)
    env["PATH"] = os.pathsep.join([str(kit/"bin"), str(engine/"qemu/bin"), env["PATH"]])
    return root, kit/CTL, env


def require_migrations(conf, *, initializing=False):
    """Even `list` in d06718d migrates every registered VM before reading it.

    A new *empty* registry may be initialized by the pinned ctl itself. Never
    manufacture a record, accept a missing one on a clone, or migrate an EFI
    containing HAO's custom kexts (migration 4 would rebuild that image).
    """
    record = local(conf, "migrations.toml")
    if initializing and not record.exists() and not (conf/"vms.toml").exists():
        return
    try:
        with record.open("rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError("Missing or unreadable migration record. Restore the matching lab config.") from exc
    if data != {"done": 7, "deferred": []} or type(data["done"]) is not int:
        raise ValueError("Unexpected migration state for d06718d. No automatic EFI conversion allowed.")


def registry(rows, name, directory):
    matches = [r for r in rows if r["name"] == name]
    if len(matches) != 1 or Path(matches[0]["dir"]).resolve() != directory:
        raise ValueError("Missing, ambiguous or redirected VM")
    return matches[0]


def validate(config, directory, name=NAME):
    if (config["name"], config["profile"], config["graphics"], config["gpu"]["select"]) != (
            name, "q35-x86_64", "reims-vgpu", "1002:1900"):
        raise ValueError("Expected the x86-64 Radeon 780M lab")
    q = config["q35"]
    if name in ("golden27", "studio27") and config.get("network", {}).get("enabled") is not False:
        raise ValueError("Golden Gate must remain offline")
    if name == "studio27" and (q.get("cpu_model") != "Skylake-Client-noTSX-IBRS" or
                               q.get("cpu_flags") != STUDIO_CPU):
        raise ValueError("Unexpected HAO CPU profile")
    if q.get("installer"):
        raise ValueError("Installer attached. Finish installation and eject it before daily use.")
    if any(config.get(k) for k in ("extra_args", "env", "usb", "host_disks")):
        raise ValueError("Review custom devices or environment before starting")
    if config.get("audio", {}).get("enabled"):
        raise ValueError("Keep stock two-way audio disabled for the playback-only lab")
    for rel, target in [(config["disk"], "disk.qcow2"), (q["opencore"], "opencore.qcow2"),
                        (q["firmware_code"], "OVMF_CODE.fd"), (q["firmware_vars"], "OVMF_VARS.fd")]:
        if rel != target or not local(directory, rel).is_file():
            raise ValueError("Unexpected or missing lab disk")
    controller = "virtio" if name == "studio27" else "nvme"
    if config["disk_format"] != "qcow2" or q["disk_controller"] != controller:
        raise ValueError(f"Expected a qcow2 system disk on {controller}")


def verify_command(command, *, offline=False):
    # Do not log the whole command. It contains private VM identifiers.
    accelerators = re.findall(r"(?:^|\s)-accel\s+['\"]?([^'\"\s]+)", command)
    if accelerators != ["whpx,nested-virt=off"]:
        raise ValueError("Expected one WHPX accelerator, with no fallback")
    if offline:
        net = re.findall(r"(?:^|\s)-{1,2}(?:nic|netdev|net)(?=\s|=|$)", command)
        if len(net) != 1 or not re.search(r"""(?:^|\s)-nic\s+(?:none|'none'|"none")(?=\s|$)""", command):
            raise ValueError("Golden Gate requires a single -nic none")
    if re.search(r"physicaldrive|host_device|hostfwd=|guestfwd=|usb-host|cache.no-flush=on|"
                 r"input-streams=[1-9]|in\.voices=[1-9]|hda-(?:duplex|micro)|id=audioin|"
                 r"cache=unsafe|id=installer,|\baccel=tcg\b", command, re.I):
        raise ValueError("Unexpected forwarding, unsafe disk settings or device")


def verify_studio(command, engine, directory):
    """Check the effective CPU setting after reims-ctl inserts its Zen 4 default."""
    verify_command(command, offline=True)
    flat = command.replace("\\\n", " ").replace("\\", "/").lower()
    flat = re.sub(r"/+", "/", flat)
    if not re.search(r"(?m)^exec [\"']?" + re.escape(engine.as_posix().lower()) + r"[\"']?\s", flat):
        raise ValueError("Unexpected QEMU executable")
    cpus = re.findall(r'''(?:^|\s)-cpu\s+(?:'([^']+)'|"([^"]+)"|(\S+))''', flat)
    if len(cpus) != 1:
        raise ValueError("Expected one CPU model")
    cpu = ''.join(cpus[0])
    if not (cpu.startswith("skylake-client-notsx-ibrs,") and cpu.endswith("," + STUDIO_CPU)):
        raise ValueError("Expected the HAO CPU flags at the end of -cpu")
    features = [v for v in cpu.split(',') if 'avx512' in v]
    if features not in (["x-avx512-xstate=off"], ["x-avx512-xstate=on", "x-avx512-xstate=off"]):
        raise ValueError("Unverified AVX-512 state or instruction set")
    if flat.count("virtio-blk-pci,drive=disk,iothread=io0,addr=0x6") != 1:
        raise ValueError("Unexpected disk controller for studio27")
    if (flat.count("file=") != 5 or "-snapshot" in flat or "-blockdev" in flat or
            any((directory / f).as_posix().lower() not in flat
                for f in ("disk.qcow2", "opencore.qcow2", "OVMF_CODE.fd", "OVMF_VARS.fd"))):
        raise ValueError("Unexpected disk layout in studio27")


def studio_disks(ctl, directory, env):
    """Reject dependent or redirected disks on every cold start. No repair writes."""
    kit = ctl.parent.parent
    verify_files(kit, {'qemu/bin/qemu-img.exe': IMG_SHA})
    img = kit/'qemu/bin/qemu-img.exe'
    for name, size in [('disk.qcow2', 101*2**30), ('opencore.qcow2', 128*2**20)]:
        path = local(directory, name)
        if path != directory/name or path.stat().st_nlink != 1:
            raise ValueError('Expected private disk files in studio27')
        info = json.loads(subprocess.check_output(
            [img, 'info', '-f', 'qcow2', '--output=json', path], env=env))
        if (info['format'] != 'qcow2' or info['virtual-size'] != size or
                'backing-filename' in info or 'full-backing-filename' in info or
                info.get('dirty-flag') or info['format-specific']['data'].get('corrupt') or
                info['format-specific']['data'].get('data-file')):
            raise ValueError('Expected healthy standalone studio27 images. Inspect offline.')


def start_flags(headless, silent):
    flags = ["--headless"] if headless else []
    if not silent:
        flags.append("--extra-args=" + PLAYBACK)
    return flags


class Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (n, ctypes.c_uint64) for n in ("total", "physical", "limit", "commit",
                                      "virtual", "free_virtual", "extended")]


def resources():
    m = Memory()
    m.length = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise ctypes.WinError()
    return m.physical // MIB, m.commit // MIB


def capacity(physical, commit, free_disk, guest):
    if min(physical, commit) < guest + 2048:
        raise ValueError(f"Not enough host headroom for {guest} MiB. Free/commit {physical}/{commit} MiB")
    if free_disk < 16*1024:
        raise ValueError("Less than 16 GiB of disk space available")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path(r"D:\Reims-macOS27\work"))
    parser.add_argument("--silent", action="store_true", help="Cold-start without sound devices")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--golden", action="store_true", help="Select the original Golden Gate lab")
    group.add_argument("--studio", action="store_true", help="Select the isolated Zen 4 and 780M test copy")
    parser.add_argument("--stock-engine", action="store_true", help="Use the stock engine on studio27")
    parser.add_argument("action", choices=["status", "check", "open", "headless", "view", "stop"])
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows x64 is required")
    if args.stock_engine and not args.studio:
        parser.error("--stock-engine requires --studio")
    lab = "studio" if args.studio else "golden" if args.golden else "office"
    name = LABS[lab]
    # Always allow status and a graceful shutdown using the fixed upstream ctl.
    video = args.studio and not args.stock_engine and args.action in ("check", "headless", "open")
    root, ctl, env = paths(args.work, lab, video=video)
    os.chdir(root)
    os.environ.update({k: env[k] for k in ("TMP","TEMP")})
    directory = local(root, name)

    def call(*cmd, capture=False, environment=env):
        require_migrations(Path(environment["REIMS_CTL_CONFIG_DIR"]))
        r = subprocess.run([ctl, *cmd], env=environment, check=True, encoding="utf8",
                           errors="replace", stdout=subprocess.PIPE if capture else None)
        return r.stdout

    def state():
        return registry(json.loads(call("list", "--json", capture=True)), name, directory)

    row = state()
    action = args.action
    with local(directory, "vm.toml").open("rb") as f:
        config = tomllib.load(f)
    if action == "status":
        print(json.dumps({k: row.get(k) for k in ("name","state","pid","headless")} |
                         {"installer_attached": bool(config["q35"].get("installer")),
                          "free_and_commit_mib": resources()}))
        return
    if action == "stop":
        if row["state"] != "running" or not row.get("pid"):
            raise ValueError("VM is not running")
        call("stop", name, "--timeout", "0")
        return
    if row["state"] == "stopped" and not row.get("pid") and action != "view":
        validate(config, directory, name)
        for group in LABS:
            other_root = local(root.parent, group)
            if not (other_root/"conf").is_dir():
                continue
            other_env = env | {"REIMS_CTL_CONFIG_DIR": str(local(other_root, "conf")),
                               "REIMS_CTL_DATA_DIR": str(local(other_root, "data"))}
            rows = json.loads(call("list", "--json", capture=True, environment=other_env))
            if any(vm["state"] != "stopped" or vm.get("pid") for vm in rows):
                raise ValueError("Another x86 lab is active. Shut it down normally first.")
        other = local(root.parent, "reims")
        if (other/"conf").is_dir():
            arm_env = env | {"REIMS_CTL_CONFIG_DIR":str(other/"conf"),
                             "REIMS_CTL_DATA_DIR":str(other/"data"),
                             "XDG_CACHE_HOME":str(other/"cache"),
                             "TEMP":str(other/"tmp"), "TMP":str(other/"tmp"),
                             "REIMS_CTL_QEMU":str(Path(env["REIMS_CTL_QEMU"]).with_name(
                                 "qemu-system-aarch64.exe"))}
            for arm in json.loads(call("list", "--json", capture=True, environment=arm_env)):
                if arm["name"] == "arm27" and (arm["state"] != "stopped" or arm["pid"]):
                    raise ValueError("ARM lab is active. Shut it down normally first.")
        capacity(*resources(), shutil.disk_usage(root).free // MIB, config["memory_mib"])
        flags = start_flags(action == "headless", args.silent or args.studio)
        if args.studio:
            studio_disks(ctl, directory, env)
        preview = call("command", name, *flags, capture=True)
        if args.studio:
            verify_studio(preview, Path(env["REIMS_CTL_QEMU"]), directory)
        else:
            verify_command(preview, offline=args.golden)
        if action == "check":
            print("WHPX,", config["q35"]["disk_controller"], "disk, RAM and launch flags checked (no guest boot)")
            return
        call("start", name, *flags)
        time.sleep(2)
        row = state()
        if row["state"] != "running":
            raise ValueError(f"VM exited on startup. Check {name}/logs locally.")
        return
    if action not in ("view", "open") or row["state"] != "running" or not row.get("pid"):
        raise ValueError("Expected a stopped VM for check/start or a live VM for viewing")
    if not row["headless"]:
        print("The Reims window is already open.")
        return
    sys.path.insert(0, str(TOOL.parent/"reims-arm64"))
    import viewer
    viewer.run(name)


if __name__ == "__main__":
    main()
