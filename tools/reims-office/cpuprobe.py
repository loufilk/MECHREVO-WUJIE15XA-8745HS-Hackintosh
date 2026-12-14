"""Diskless single-core comparison. Host wall time includes guest I/O, polling and scheduling."""
import argparse
import json
from pathlib import Path
import shutil
import statistics
import struct
import subprocess
import tempfile
import time

from office26 import KIT

CASES=("whpx","arm-tcg","x86-tcg")
EXPECTED=3180511018


def command(qemu,case):
    if case not in CASES:
        raise ValueError("Unknown accelerator")
    arm=case=="arm-tcg"
    arch="aarch64" if arm else "x86_64"
    accel="whpx,nested-virt=off" if case=="whpx" else "tcg,thread=multi,tb-size=32"
    common=[qemu/f"qemu-system-{arch}.exe","-machine","virt" if arm else "q35",
            "-cpu","max" if arm else "Skylake-Client-noTSX-IBRS",
            "-smp","1","-accel",accel,"-m","128M","-nic","none","-display","none",
            "-nodefaults","-no-user-config","-no-reboot","-S","-qmp","stdio"]
    if arm:
        return common+["-serial","file:ticks","-device",
                       "loader,file=loop.bin,addr=0x41000000,force-raw=on,cpu-num=0"]
    return common+["-serial","none","-bios","loop.bin","-debugcon","file:ticks"]


def run(base,qemu,case):
    binary=base/("aarch64.bin" if case=="arm-tcg" else "x86_64.bin")
    with tempfile.TemporaryDirectory(dir=base) as wd:
        root=Path(wd)
        shutil.copyfile(binary,root/"loop.bin")
        ticks=root/"ticks"
        out=root/"qmp"
        with out.open("wb") as stdout,(root/"err").open("wb") as errors:
            p=subprocess.Popen(command(qemu,case),cwd=root,stdin=subprocess.PIPE,
                               stdout=stdout,stderr=errors,
                               creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            def send(op):
                p.stdin.write(json.dumps({"execute":op}).encode()+b"\n")
                p.stdin.flush()
            def wait_for(path,n):
                limit=time.perf_counter()+15
                while not path.exists() or path.stat().st_size<n:
                    if p.poll() is not None or time.perf_counter()>limit:
                        raise RuntimeError(f"{case}: timeout or VM exit, waiting for {n} bytes: "
                                           +(root/"err").read_text(errors="replace")[-275:])
                    time.sleep(.001)
                return time.perf_counter()
            try:
                wait_for(out,1)
                deadline=time.perf_counter()+5
                while b"\n" not in out.read_bytes():
                    if time.perf_counter()>deadline:
                        raise RuntimeError("Missing QMP greeting")
                    time.sleep(.005)
                send("qmp_capabilities")
                while b'"return"' not in out.read_bytes():
                    if time.perf_counter()>deadline:
                        raise RuntimeError("Missing QMP capabilities")
                    time.sleep(.005)
                send("cont")
                times=[wait_for(ticks,1+4*i) for i in range(6)]
                send("quit")
                if p.wait(timeout=5)!=0:
                    raise RuntimeError("QEMU failed")
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
                p.stdin.close()
        tag,*values=struct.unpack("<c5I",ticks.read_bytes())
        if tag!=b"Q" or values!=[EXPECTED]*5:
            raise ValueError("Wrong loop result")
        ms=[round(1000*(y-x),2) for x,y in zip(times,times[1:])]
        if min(ms)<10:
            raise RuntimeError("Insufficient host timing resolution")
        return dict(case=case,first_ms=ms[0],warm_ms=ms[1:],
                    median_ms=statistics.median(ms[1:]),checksum=values[-1])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base",type=Path,required=True)
    parser.add_argument("cases",nargs="+",choices=CASES)
    args=parser.parse_args()
    base=args.base.resolve(strict=True)
    qemu=base.parent/"reims/chain"/KIT/"qemu/bin"
    for case in args.cases:
        print(json.dumps(run(base,qemu,case)),flush=True)
