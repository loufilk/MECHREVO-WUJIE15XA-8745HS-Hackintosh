"""Stage offline maintenance files. Hold the known fixed-address Phoenix release for research."""
import argparse
import shutil
import tempfile
from pathlib import Path
from assets import ASSETS, LOCAL, archive, publish


def gpu_release_note(z):
    """Inspect the actual release scripts without executing or unpacking them."""
    base = 'nullarc-0.4.0-alpha/'
    chain = [('install.sh', 'local.phxboot.plist'), ('gpu/phxboot.sh', 'full.sh'),
             ('gpu/full.sh', 'bringup5.sh')]
    for path, target in chain:
        if target not in z.read(base + path).decode():
            raise ValueError('Unreviewed GPU startup chain')
    script = z.read(base + 'gpu/bringup5.sh').decode()
    if not any(row.strip().startswith('P raw 0x5 0x08000000 0x80 ') for row in script.splitlines()):
        raise ValueError('Unexpected GPU layout code. Review before staging.')
    return ('X5HP4NAG 暂缓安装 nullarc 0.4.0-alpha。启动脚本使用固定的 TMR 地址，'
            '没有按本机显存布局生成。勿按旧安装指南直接运行。详见 tools/x5hp4nag/NATIVE.md。\n')


def prepare(offline):
    target = LOCAL / "AfterInstall"
    if target.exists():
        raise FileExistsError(f"Move the previous kit before rebuilding: {target}")
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
        stage = Path(tmp) / target.name
        stage.mkdir()
        sums = []
        for name in ("nullarc", "YT6801"):
            with archive(name, offline) as z:
                source = Path(z.filename)
                if name == "nullarc":
                    kext = "PhxBringup.kext/Contents/MacOS/PhxBringup"
                    with archive("PhxBringup", offline) as single:
                        if z.read("nullarc-0.4.0-alpha/EFI/OC/Kexts/" + kext) != single.read(kext):
                            raise ValueError("Different PhxBringup builds")
                    (stage / 'GPU-HOLD.txt').write_text(gpu_release_note(z), encoding='utf-8')
                    continue
                shutil.copyfile(source, stage / source.name)
                sums.append(f"{ASSETS[name][1]}  {source.name}\n")
        (stage / "SHA256SUMS").write_bytes("".join(sums).encode())
        script = Path(__file__).with_name("maintenance.sh")
        (stage / script.name).write_bytes(script.read_bytes().replace(b"\r\n", b"\n"))
        publish(stage, target)
    print(f"Prepared {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    prepare(parser.parse_args().offline)
