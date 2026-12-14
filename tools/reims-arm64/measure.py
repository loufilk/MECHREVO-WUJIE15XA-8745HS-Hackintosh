"""Local QMP timings. No saved desktop frames or network listeners."""
import argparse
import math
from pathlib import Path
import statistics
import tempfile
import time
import tkinter as tk

import reims27
from viewer import Display, frame_path, key


def describe(name, values):
    print(f"{name} n={len(values)} mean_ms={statistics.mean(values):.2f} "
          f"p50_ms={statistics.median(values):.2f} "
          f"p95_ms={sorted(values)[math.ceil(len(values)*.95)-1]:.2f}")


def compare(display, ppm):
    paths = {"ppm": ppm, "png": ppm.with_suffix(".png")}
    window = tk.Tk()
    window.withdraw()
    label = tk.Label(window)
    label.pack()
    samples = {fmt: [] for fmt in paths}
    try:
        # One warmup each, then alternate the order of paired measurements.
        for index, fmt in enumerate(["ppm", "png"] + ["png", "ppm", "ppm", "png"] * 7):
            t = time.perf_counter()
            image = display.frame(paths[fmt])
            label.configure(image=image)
            label.image = image
            window.update_idletasks()
            elapsed = 1000 * (time.perf_counter() - t)
            if (image.width(), image.height()) != (1280, 800):
                raise ValueError("Expected 1280x800")
            if index > 1:
                samples[fmt].append(elapsed)
            time.sleep(.03)
        for fmt, timings in samples.items():
            describe(fmt, timings)
    finally:
        window.destroy()


def sample(display, ppm):
    display.request("screendump", device="gfx", head=0, filename=str(ppm), format="ppm")
    data = ppm.read_bytes()
    if not data.startswith(b"P6\n1280 800\n255\n") or len(data) != 3072016:
        raise ValueError("Expected 1280x800 P6 display")
    # Sample the red channel on an 8px grid, excluding menu bar and Dock.
    return b"".join(data[16 + 3*(y*1280+120):16 + 3*(y*1280+1160):24]
                    for y in range(85, 700, 8))


def changed(before, after):
    return sum(abs(a-b) > 20 for a, b in zip(before, after)) / len(before)


def finder(display, ppm, close=False):
    if close:
        print("Focus the empty test Finder window. The command will send ⌘W once.")
    else:
        print("Bring Finder to the front with no open windows. The command will send ⌘N once.")
    if input("Type FINDER to start: ") != "FINDER":
        return
    old = sample(display, ppm)
    time.sleep(.4)
    initial = sample(display, ppm)
    if changed(old, initial) > .007:
        raise RuntimeError("Unstable baseline; no key sent")
    start = time.perf_counter()
    shortcut = "w" if close else "n"
    try:
        display.send([key("meta_l", True), key(shortcut, True)])
        time.sleep(.122)
    finally:
        display.send([key(shortcut, False), key("meta_l", False)])
    previous = 0
    while time.perf_counter() - start < 140:
        t = time.perf_counter()
        current = sample(display, ppm)
        elapsed = time.perf_counter() - start
        if changed(initial, current) > .03:
            print(f"Change observed in ({1000*previous:.0f}, {1000*elapsed:.0f}] ms. "
                  "Confirm that Finder responded as intended.")
            return
        previous = elapsed
        time.sleep(max(.005, (.09 if elapsed < 5 else .25) - (time.perf_counter()-t)))
    print("No significant change observed in 140 seconds.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--office26", action="store_true", help="Use the separate x86 office lab")
    parser.add_argument("action", choices=["compare", "finder", "close-finder"])
    args = parser.parse_args()
    if args.office26:
        import os
        folder = (args.root or Path(r"D:\Reims-macOS27\work\office")).resolve(strict=True)
        if folder.drive.upper() == "C:":
            parser.error("Choose a data drive")
        os.chdir(folder)
        screen = Display("office26")
    else:
        reims27.configure(args.root or Path(r"D:\Reims-macOS27\work\reims"))
        screen = Display(reims27.NAME)
    if not screen.request("query-status")["running"]:
        raise SystemExit("Start or resume the guest first")
    with tempfile.TemporaryDirectory(prefix="measure-", dir="tmp") as directory:
        path = frame_path(directory)
        if path.suffix != ".ppm":
            raise SystemExit("Unable to configure a temporary PPM file")
        if args.action == "compare":
            compare(screen, path)
        else:
            finder(screen, path, close=args.action == "close-finder")
