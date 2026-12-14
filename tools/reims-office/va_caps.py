"""Query the actual Windows Mesa/VA backend of this Reims build. No video capture."""
import argparse
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import re

from office26 import KIT

DLLS={
    "libva.dll":"8b0d1d977936143fc87181fb98367a1c03dce58efeab54c75373549e9c6adc5e",
    "libva_win32.dll":"d6129583255e5cbe28e2f8f15419294ae27aa3e2be5c96d252763c002fa05065",
    "vaon12_drv_video.dll":"846fb238349236a6fa081c908c3e77b83b41d3bda39236800a50db9449229e09",
}
P,I=c.c_void_p,c.c_int
PI=c.POINTER(I)


def bind(lib,name,out,*args):
    f=getattr(lib,name)
    f.restype=out
    f.argtypes=list(args)
    return f


def check(status):
    if status:
        raise RuntimeError(f"VA-API returned {status}")


def values(size,func,*args):
    if not 1<=size<=4096:
        raise ValueError("Unexpected VA table size")
    items=(I*size)()
    n=I()
    check(func(*args,items,c.byref(n)))
    if not 0<=n.value<=size:
        raise ValueError("Bad VA item count")
    return items[:n.value]


def caps(va,display):
    profile=bind(va,"vaProfileStr",c.c_char_p,I)
    entry=bind(va,"vaEntrypointStr",c.c_char_p,I)
    vendor=bind(va,"vaQueryVendorString",c.c_char_p,P)(display).decode()
    if "780M" not in vendor:
        raise ValueError("Unexpected adapter")
    ps=values(bind(va,"vaMaxNumProfiles",I,P)(display),
              bind(va,"vaQueryConfigProfiles",I,P,PI,PI),display)
    query=bind(va,"vaQueryConfigEntrypoints",I,P,I,PI,PI)
    maximum=bind(va,"vaMaxNumEntrypoints",I,P)(display)
    modes={profile(p).decode():[entry(e).decode() for e in values(maximum,query,display,p)]
           for p in ps}
    return {"driver":vendor,"profiles":modes}


def probe(work):
    log=work/"office/office26/logs/qemu.log"
    matches=re.findall(rb"VA-API at the DXGI adapter of LUID 0x([0-9a-fA-F]{1,16}):",
                       log.read_bytes())
    if not matches:
        raise ValueError("No Reims VA adapter in this log")
    luid=c.c_uint64(int(matches[-1],16))
    directory=(work/"reims/chain"/KIT/"qemu/bin").resolve(strict=True)
    for name,digest in DLLS.items():
        with (directory/name).open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                raise ValueError(f"Wrong DLL build: {name}")
    os.environ["LIBVA_DRIVERS_PATH"]=str(directory)
    os.environ["LIBVA_DRIVER_NAME"]="vaon12"
    with os.add_dll_directory(str(directory)):
        va=c.CDLL(str(directory/"libva.dll"))
        win=c.CDLL(str(directory/"libva_win32.dll"))
        display=bind(win,"vaGetDisplayWin32",P,P)(c.byref(luid))
        if not display:
            raise RuntimeError("DXGI adapter not found")
        major,minor=I(),I()
        check(bind(va,"vaInitialize",I,P,PI,PI)(display,c.byref(major),c.byref(minor)))
        try:
            return caps(va,display)
        finally:
            check(bind(va,"vaTerminate",I,P)(display))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,default=Path(r"D:\Reims-macOS27\work"))
    print(json.dumps(probe(parser.parse_args().work),indent=2))
