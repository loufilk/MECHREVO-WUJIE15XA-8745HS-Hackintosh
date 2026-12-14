"""Independently decode the streams emitted by office_780m_annex_b."""
import argparse
from pathlib import Path
import av


def validate(folder):
    streams = sorted(folder.glob("profile-*.h264"))
    if len(streams) != 6:
        raise ValueError("Expected all six streams")
    keys = set()
    for name in streams:
        _, profile, height = name.stem.split("-")
        h = int(height)
        if h not in (720,1080):
            raise ValueError(name)
        w = h * 16 // 9
        keys.add((profile, h))
        n = 0
        worst = 0
        with av.open(str(name), "r", format="h264") as stream:
            for frame in stream.decode(video=0):
                if frame.is_corrupt or (frame.width,frame.height)!=(w,h) or frame.format.name!="yuv420p":
                    raise ValueError(f"{name}: corrupt or unexpected frame {n}")
                # Frame 4 was deliberately lost. Stream frame 4 is now source frame 5.
                if n in (0,4) and not frame.key_frame:
                    raise ValueError(f"Expected a keyframe at {n}")
                x = 12*(n if n<4 else n+1)
                plane = frame.planes[0]
                data = memoryview(plane)
                for y in [4, h//2, h-5]:
                    for column, expected in [(x+6,225),(x+154,225),(x+166,48),(w-4,48)]:
                        error = abs(data[plane.line_size*y+column]-expected)
                        worst = max(worst,error)
                        if error>24:
                            raise ValueError(f"{name} frame {n}: luma error {error}")
                n += 1
        if n!=60:
            raise ValueError(f"{name}: expected 60 frames after recovery, got {n}")
        print(name.name, "decoded",n,"max sampled luma error", worst)
    if len(keys)!=6 or len({p for p,h in keys})!=3:
        raise ValueError("Duplicate or missing profiles")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    validate(parser.parse_args().folder)
