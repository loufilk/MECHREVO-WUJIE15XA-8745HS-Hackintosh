"""Exercise the ARM64 TCG code cache in an isolated machine, with no guest disk or network.

One ARM core executes a generated stream of small direct branches. It writes a
counter tick and a checksum after each pass to the virt board's UART. The other
cores stay in PSCI power-off. This measures translation/reuse, not macOS speed.
"""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time


def words(*a):
    return struct.pack("<%dI" % len(a), *a)


def store_reg():
    # Write x9 little endian, eight bytes to the PL011 data register at x10.
    return words(0x39000149, 0xd348fd29) * 8  # strb w9,[x10]; lsr x9,x9,#8


def program(blocks, passes):
    if not 1 <= blocks <= 7_000_000 or not 1 <= passes <= 10:
        raise ValueError("Payload size or loop count out of bounds")
    emit = store_reg()
    stamp = words(0xd53be049) + emit  # mrs x9, cntvct_el0
    header = words(0xd2a1200a, 0xd280000c | (passes << 5), 0xd53be009) + emit
    # Reset x0/x2/x3 before each pass, then do three integer ops per branch.
    init = words(0xd2800000, 0xd2800002, 0xd2800003) + stamp
    block = words(0x91000400, 0xca000042, 0x8b020063, 0x14000001)
    tail = stamp + words(0xaa0303e9) + emit + words(0xd100058c, 0xb400004c)
    disp = -(len(init) + len(block) * blocks + len(tail)) // 4
    end = words(0x14000000 | (disp & 0x3ffffff), 0xd503207f, 0x17ffffff)
    return header + init + block * blocks + tail + end


def expected(n):
    # XOR of 1..i cycles through i, 1, i+1, 0 for i%4 == 0,1,2,3.
    q, r = divmod(n, 4)
    return 4*q*q + 4*q + (0, 1, 4*q+4, 4*q+4)[r]


def request(proc, op, **args):
    proc.stdin.write(json.dumps({"execute": op, "arguments": args}).encode() + b"\n")
    proc.stdin.flush()
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("QEMU closed QMP unexpectedly")
        msg = json.loads(line)
        if "event" in msg:
            continue
        if "error" in msg:
            raise RuntimeError(msg["error"])
        return msg["return"]


def run(exe, base, blocks, passes, cache):
    if cache and not 32 <= cache <= 2048:
        raise ValueError("Cache outside test range")
    with tempfile.TemporaryDirectory(dir=base) as wd:
        root = Path(wd)
        (root/"probe.bin").write_bytes(program(blocks, passes))
        accel = "tcg,thread=multi" + (f",tb-size={cache}" if cache else "")
        cmd = [str(exe), "-machine", "virt", "-nodefaults", "-no-user-config",
               "-display", "none", "-nic", "none", "-accel", accel, "-cpu", "max",
               "-smp", "4", "-m", "256M", "-S", "-serial", "file:ticks",
               "-qmp", "stdio", "-device",
               "loader,file=probe.bin,addr=0x41000000,force-raw=on,cpu-num=0"]
        with subprocess.Popen(cmd, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            try:
                if not json.loads(proc.stdout.readline()).get("QMP"):
                    raise RuntimeError("Missing QMP")
                request(proc, "qmp_capabilities")
                t0 = time.perf_counter()
                request(proc, "cont")
                f = root / "ticks"
                while not f.exists() or f.stat().st_size < 8 + passes * 24:
                    if proc.poll() is not None or time.perf_counter() - t0 > 150:
                        raise RuntimeError("UART timeout")
                    time.sleep(.01)
                elapsed = time.perf_counter() - t0
                jit = request(proc, "human-monitor-command", **{"command-line":"info jit"})
                request(proc, "quit")
                proc.wait(timeout=6)
            finally:
                if proc.poll() is None:
                    proc.kill()
        data = f.read_bytes()
        freq, = struct.unpack_from("<Q", data)
        durations = []
        for i in range(passes):
            a, b, check = struct.unpack_from("<3Q", data, 8 + i * 24)
            if b <= a or check != expected(blocks):
                raise ValueError(f"Bad guest result {a} {b} {check}, expected {expected(blocks)}")
            durations.append(round((b-a)*1000/freq, 3))
        size, capacity = map(int, re.search(r"gen code size\s+(\d+)/(\d+)", jit).groups())
        flushes = int(re.search(r"TB flush count\s+(\d+)", jit).group(1))
        return dict(blocks=blocks, cache_mib=round(capacity/2**20, 1),
                    resident_code_mib=round(size/2**20, 1), flushes=flushes,
                    ms=durations, actual_wall_s=round(elapsed, 2), checksum=check)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--qemu", required=True, type=Path)
    ap.add_argument("--base", required=True, type=Path)
    ap.add_argument("--blocks", type=int, default=100000)
    ap.add_argument("--passes", type=int, default=3)
    ap.add_argument("--cache", nargs="+", type=int, default=[0])
    args = ap.parse_args()
    for size in args.cache:
        print(json.dumps(run(args.qemu.resolve(strict=True), args.base.resolve(strict=True),
                             args.blocks, args.passes, size)), flush=True)
