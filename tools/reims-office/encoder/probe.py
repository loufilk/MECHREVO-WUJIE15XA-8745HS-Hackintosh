"""Build the isolated Reims upload test and verify all six streams. Requires PyAV."""
import argparse
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from va_caps import probe
from office26 import KIT


def run(work,name,fine):
    if not re.fullmatch(r"[a-z0-9_-]+",name):
        raise ValueError("Choose a new alphanumeric run name")
    root = work/"office"
    source = root/"experimental/crates/reims-vgpu-video"
    if not (source/"Cargo.toml").is_file():
        raise ValueError("Stage the pinned source under office/experimental first")
    project = root/"codec-probe"
    (project/"src").mkdir(parents=True,exist_ok=True)
    for filename in ("main.rs","win_h264.rs"):
        shutil.copyfile(HERE/filename,project/"src"/filename)
    shutil.copyfile(HERE/"Cargo.lock",project/"Cargo.lock")
    (project/"Cargo.toml").write_text(
        '[package]\nname="office-codec"\nversion="0.1.0"\nedition="2024"\n'
        '[dependencies]\nreims-vgpu-video={path="../experimental/crates/reims-vgpu-video"}\n'
        '[workspace]\n', encoding="utf8")
    log = (root/"office26/logs/qemu.log").read_bytes()
    match = re.findall(rb"VA-API at the DXGI adapter of LUID 0x([0-9a-fA-F]{1,16}):",log)
    if not match:
        raise ValueError("Expected an existing 780M lab log")
    print(probe(work)["driver"],flush=True)
    bindir = work/"reims/chain"/KIT/"qemu/bin"
    target = project/"target"
    env = os.environ | {"TEMP":str(root/"tmp"),"TMP":str(root/"tmp"),
                        "CARGO_TARGET_DIR":str(target), "CARGO_HOME":str(work/"engine/cargo")}
    subprocess.run(["cargo","build","--release","--locked","-j","2"],
                   cwd=project,env=env,check=True)
    env.update(PATH=str(bindir)+os.pathsep+env["PATH"],REIMS_LAB_780M_H264="1",
               OFFICE_ADAPTER=str(int(match[-1],16)))
    output = project/name
    subprocess.run([target/"release/office-codec.exe",output,*(["--fine"] if fine else [])],
                   cwd=project,env=env,check=True)
    subprocess.run([sys.executable,"-B",HERE/"validate.py",output],env=env,check=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--work",type=Path,default=Path(r"D:\Reims-macOS27\work"))
    parser.add_argument("--fine",action="store_true")
    args=parser.parse_args()
    run(args.work.resolve(strict=True),args.name,args.fine)
