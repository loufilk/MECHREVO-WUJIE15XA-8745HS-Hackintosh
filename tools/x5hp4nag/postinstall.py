"""Stage the original release archives for an offline Mac, without executing them."""
import argparse
import shutil
import tempfile
from pathlib import Path
from assets import ASSETS, LOCAL, archive, publish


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
