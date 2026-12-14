"""Check every synthetic AVCC frame with a separate software decoder (PyAV)."""
import argparse
from pathlib import Path
import struct

import av


def read_packet(f):
    size, = struct.unpack("<I",f.read(4))
    if not 0 < size < 8*1024*1024:
        raise ValueError("Invalid packet size")
    data=f.read(size)
    if len(data)!=size:
        raise ValueError("Truncated packet")
    return data


def check(stream,h):
    w=h*16//9
    dec=av.CodecContext.create("h264","r")
    dec.thread_count=1
    n=0
    worst=0
    with stream.open("rb") as f:
        dec.extradata=read_packet(f)
        for i in range(181):
            packet=av.Packet(read_packet(f)) if i<180 else None
            for frame in dec.decode(packet):
                if ((frame.width,frame.height)!=(w,h) or frame.is_corrupt
                        or frame.format.name not in ("yuv420p","yuvj420p")):
                    raise ValueError(f"Bad decoded frame {n}")
                plane=frame.planes[0]
                data=memoryview(plane)
                left=12*n%(w-160)
                # Check the moving bar and background inside each decoded luma plane.
                for y in [4,h//2,h-5]:
                    for x in [left+40,left+120,(left+w//2)%w]:
                        expected=225 if left<=x<left+160 else 32+((y+n*3)//10)%100
                        delta=abs(data[plane.line_size*y+x]-expected)
                        worst=max(worst,delta)
                        if delta>24:
                            raise ValueError(f"{stream.name} frame {n}: luma error {delta}")
                n+=1
        if n!=180 or f.read(1):
            raise ValueError("Frame count or stream length mismatch")
    print(stream.name,"decoded",n,"worst_luma_error",worst)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    folder=parser.parse_args().directory
    for profile in ("H264ConstrainedBaseline","H264Main","H264High"):
        for height in [720,1080]:
            check(folder/f"{profile}-{height}.avcc",height)
