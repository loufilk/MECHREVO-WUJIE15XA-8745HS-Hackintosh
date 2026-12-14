"""Pinned upstream artifacts. Only the selected kext trees enter the local EFI."""
import hashlib
import shutil
import stat
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"
CACHE = LOCAL / "cache"

ASSETS = {
    "OpenCore": (
        "https://github.com/acidanthera/OpenCorePkg/releases/download/1.0.8/OpenCore-1.0.8-RELEASE.zip",
        "2011e8b7216ecb2645d97ea710df965947edd406846e92050b9bc4190be6d27b",
    ),
    "SimpleHDA": (
        "https://github.com/laobamac/SimpleHDA/releases/download/v1.0.0/SimpleHDA-Tahoe-v1.0.0-RELEASE.zip",
        "89198256664078c91155d673ee7cebb08134dad1b71d5e34b0aa4ef0d4877f8f",
    ),
    "AMFIPass": (
        "https://raw.githubusercontent.com/dortania/OpenCore-Legacy-Patcher/"
        "410815b2efe6a3301652bc8b741b60dd5e09f387/payloads/Kexts/Acidanthera/AMFIPass-v1.4.1-RELEASE.zip",
        "07b266145906db41f4b13a7938fbb173ea28888cc1fa65f84417f8820adc961e",
    ),
    "PhxBringup": (
        "https://github.com/luuumi-dev/nullarc/releases/download/v0.4.0-alpha/PhxBringup.kext-0.4.0-alpha.zip",
        "e1fcd008b82fb7a7df165369d1657e3580798de9ed1cfc07be1f8e92dccb6ada",
    ),
    "nullarc": (
        "https://github.com/luuumi-dev/nullarc/releases/download/v0.4.0-alpha/nullarc-0.4.0-alpha.zip",
        "dcfeaa04917719683487b24259933b6ea84513a840cc862a68cd91205af47bbb",
    ),
    "YT6801": (
        "https://github.com/MiniYv/yt6801-for-macOS/releases/download/v1.0.13/YT6801-Installer-1.0.13.zip",
        "55ffb4b6886c64f0b0e01700ef7b9e02a48cd789f8b99741ab0c47dbe4344a1f",
    ),
}


def verify(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {path.name}")


def publish(stage, target):
    # On Windows the last file just read by a validator/scanner may still
    # be open. Retry just the final rename, never replace a previous EFI.
    for delay in (0.1, 0.2, 0.4, 0.8, 1.6, None):
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Destination exists: {target}")
        try:
            stage.rename(target)
            return
        except PermissionError:
            if sys.platform != "win32" or delay is None:
                raise
            time.sleep(delay)


def archive(name, offline):
    url, digest = ASSETS[name]
    dest = CACHE / url.rsplit("/", 1)[1]
    if not dest.is_file():
        if offline:
            raise FileNotFoundError(f"Offline cache miss: {dest}")
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"Fetching {dest.name}")
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            partial = Path(tmp) / dest.name
            with urllib.request.urlopen(url, timeout=90) as response, partial.open("xb") as out:
                shutil.copyfileobj(response, out)
            verify(partial, digest)
            partial.replace(dest)
    verify(dest, digest)
    return zipfile.ZipFile(dest)


def install_kext(name, directory, offline):
    bundle = name + ".kext"
    with archive(name, offline) as z:
        matches = [n for n in z.namelist() if n.endswith(bundle + "/Contents/Info.plist")
                   and "__MACOSX/" not in n]
        if len(matches) != 1:
            raise ValueError(f"Expected one {bundle}")
        prefix = matches[0].removesuffix("Contents/Info.plist")
        for member in z.infolist():
            if not member.filename.startswith(prefix) or member.is_dir():
                continue
            rel = PurePosixPath(member.filename[len(prefix):])
            if (rel.is_absolute() or ".." in rel.parts or ":" in str(rel) or "\\" in str(rel)
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError(f"Unsafe archive member: {member.filename}")
            dest = directory / bundle / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(z.read(member))


def tools(directory, offline):
    suffix = {"win32": ".exe", "darwin": "", "linux": ".linux"}[sys.platform]
    with archive("OpenCore", offline) as z:
        if z.read("X64/EFI/OC/OpenCore.efi") != (ROOT / "EFI/OC/OpenCore.efi").read_bytes():
            raise ValueError("OpenCore.efi differs from the pinned 1.0.8 release")
        for tool in ("ocvalidate", "macserial"):
            dest = directory / (tool + suffix)
            dest.write_bytes(z.read(f"Utilities/{tool}/{dest.name}"))
            dest.chmod(0o700)
    return directory / ("ocvalidate" + suffix), directory / ("macserial" + suffix)
