"""Resumable download of one pinned UniversalMac IPSW from Apple's CDN."""
import concurrent.futures
import hashlib
import os
from pathlib import Path
import random
import re
import shutil
import time
import urllib.request

URL = "https://updates.cdn-apple.com/2026FallFCS/c202a724-db7e-4d56-917b-110aa0226507/UniversalMac_27.2.1_26B131_Restore.ipsw"
SHA = "233e85a09887579d47d0b195e7db72be7f204261059c6946f719acf6b300814f"
SIZE = 25_595_954_706
BLOCK = 32 * 1024**2
DEST = Path(URL.rsplit("/", 1)[-1])


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download_block(part, index):
    start = index * BLOCK
    end = min(SIZE, start + BLOCK) - 1
    request = urllib.request.Request(URL, headers={
        "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity",
    })
    for attempt in range(7):
        try:
            with urllib.request.urlopen(request, timeout=40) as res:
                if res.status != 206 or res.headers.get("Content-Range") != f"bytes {start}-{end}/{SIZE}":
                    raise OSError(f"unexpected range response {res.status}")
                data = res.read(end - start + 2)
                if len(data) != end - start + 1:
                    raise OSError("wrong block length")
            break
        except (OSError, EOFError):
            if attempt == 6:
                raise
            time.sleep(min(30, 2 ** attempt) + random.random())
    with part.open("r+b", buffering=0) as f:
        f.seek(start)
        if f.write(data) != len(data):
            raise OSError("short write")
    return index, hashlib.sha256(data).hexdigest()


def checked_blocks(part, journal, count):
    done = set()
    if journal.is_file():
        with part.open("rb") as f:
            for line in journal.read_text(encoding="ascii", errors="replace").splitlines():
                if not re.fullmatch(r"[0-9]{1,6} [0-9a-f]{64}", line):
                    continue
                key, digest = line.split()
                index = int(key)
                if 0 <= index < count:
                    f.seek(index * BLOCK)
                    if hashlib.sha256(f.read(BLOCK)).hexdigest() == digest:
                        done.add(index)
    return done


def download():
    if DEST.exists():
        if checksum(DEST) != SHA:
            raise ValueError("Local IPSW digest mismatch")
        return
    part = DEST.with_suffix(".part")
    journal = DEST.with_suffix(".ranges")
    if not part.exists():
        if shutil.disk_usage(".").free < SIZE + 10 * 1024**3:
            raise OSError("Not enough free disk space")
        with part.open("xb") as f:
            f.truncate(SIZE)
    if part.stat().st_size != SIZE:
        raise ValueError("Partial image size differs")
    count = (SIZE + BLOCK - 1) // BLOCK
    done = checked_blocks(part, journal, count)
    jobs = max(1, min(8, int(os.getenv("REIMS_JOBS", "8"))))
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool, journal.open("a", encoding="ascii") as log:
        tasks = [pool.submit(download_block, part, i) for i in range(count) if i not in done]
        for task in concurrent.futures.as_completed(tasks):
            index, digest = task.result()
            log.write(f"{index} {digest}\n")
            log.flush()
            done.add(index)
            if len(done) % 16 == 0 or len(done) == count:
                print(f"IPSW {len(done)}/{count}", flush=True)
    if checksum(part) != SHA:
        raise ValueError("IPSW SHA-256 mismatch. Keep the partial file for diagnosis.")
    part.rename(DEST)
    print("Verified SHA-256", SHA, flush=True)
