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


def run(work,name,fine,annex=False,log_path=None):
    if not re.fullmatch(r"[D-Zd-z]:", work.drive):
        raise ValueError("Choose a local data drive")
    if not re.fullmatch(r"[a-z0-9_-]+",name):
        raise ValueError("Choose a new alphanumeric run name")
    root = work/"office"
    source = root/"experimental/crates/reims-vgpu-video"
    if not (source/"Cargo.toml").is_file():
        raise ValueError("Stage the pinned source under office/experimental first")
    log = (log_path or root/"office26/logs/qemu.log").read_bytes()
    match = re.findall(rb"VA-API at the DXGI adapter of LUID 0x([0-9a-fA-F]{1,16}):",log)
    if not match:
        raise ValueError("Expected an existing 780M lab log")
    print(probe(work,studio=True,log=log_path)["driver"],flush=True)
    bindir = work/"studio/chain/qemu/bin"
    env = os.environ | {"TEMP":str(root/"tmp"),"TMP":str(root/"tmp"),
                        "CARGO_HOME":str(work/"engine/cargo")}
    env.update(PATH=str(bindir)+os.pathsep+env["PATH"],REIMS_LAB_780M_H264="1",
               OFFICE_ADAPTER=str(int(match[-1],16)))
    if annex:
        output = root/("annex-"+name)
        output.mkdir(exist_ok=False)
        env.update(OFFICE_SAMPLES=str(output), CARGO_TARGET_DIR=str(root/"target"),
                   CARGO_PROFILE_RELEASE_LTO="off", CARGO_PROFILE_RELEASE_DEBUG="0",
                   CARGO_PROFILE_RELEASE_OPT_LEVEL="2", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="32",
                   CMAKE_BUILD_PARALLEL_LEVEL="2", CARGO_BUILD_JOBS="1")
        subprocess.run(["cargo","test","--locked","-p","reims-vgpu","--manifest-path",
                        root/"experimental/Cargo.toml","--release","--lib","--features","testkit",
                        "office_780m_annex_b","--","--ignored","--nocapture"],
                       cwd=work/"engine",env=env,check=True)
        subprocess.run([sys.executable,"-B",HERE/"annex.py",output],env=env,check=True)
        return
    project = root/"codec-probe"
    (project/"src").mkdir(parents=True,exist_ok=True)
    for filename in ("main.rs","win_h264.rs"):
        shutil.copyfile(HERE/filename,project/"src"/filename)
    shutil.copyfile(HERE/"Cargo.lock",project/"Cargo.lock")
    (project/"Cargo.toml").write_text(
        '[package]\nname="office-codec"\nversion="0.1.0"\nedition="2024"\n'
        '[dependencies]\nreims-vgpu-video={path="../experimental/crates/reims-vgpu-video"}\n'
        '[workspace]\n', encoding="utf8")
    target = project/"target"
    env["CARGO_TARGET_DIR"] = str(target)
    subprocess.run(["cargo","build","--release","--locked","-j","2"],
                   cwd=project,env=env,check=True)
    output = project/name
    subprocess.run([target/"release/office-codec.exe",output,*(["--fine"] if fine else [])],
                   cwd=project,env=env,check=True)
    subprocess.run([sys.executable,"-B",HERE/"validate.py",output],env=env,check=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--log",type=Path,help="Current Windows boot's local Reims log")
    parser.add_argument("--work",type=Path,default=Path(r"D:\Reims-macOS27\work"))
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--fine",action="store_true")
    group.add_argument("--annex",action="store_true",help="Test the full Reims host encoder and recovery")
    args=parser.parse_args()
    run(args.work.resolve(strict=True),args.name,args.fine,args.annex,args.log)
