"""Assemble an empty FAT16 lab disk from local test programs. Never open an existing image."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import unpack_from

HERE = Path(__file__).resolve().parent


def check_macho(data):
    if len(data)<32:
        raise ValueError("Empty executable")
    magic,cpu,_,kind,count,total = unpack_from("<6I",data)
    if (magic,cpu,kind)!=(0xfeedfacf,0x01000007,2) or 32+total>len(data):
        raise ValueError("Expected x86-64 Mach-O executable")
    p=32
    signature=False
    for _ in range(count):
        if p+8>32+total:
            raise ValueError("Truncated load command")
        op,length=unpack_from("<2I",data,p)
        if length<8 or p+length>32+total:
            raise ValueError("Bad load command")
        if op==0x1d and length==16:
            addr,n=unpack_from("<2I",data,p+8)
            signature=(addr>=32+total and n>=12 and addr+n<=len(data)
                       and data[addr:addr+4]==b"\xfa\xde\x0c\xc0")
        p+=length
    if p!=32+total or not signature:
        raise ValueError("Missing code signature container")


def build(staging,image):
    files={"METALCHK": (staging/"metalcheck-signed").read_bytes(),
           "MEETING": (staging/"meeting-signed").read_bytes()}
    for data in files.values():
        check_macho(data)
    for name in ["Run.command","Office.html"]:
        files[name]=(HERE/name).read_bytes().replace(b"\r\n",b"\n")
    size=32*1024**2
    if image.suffix!=".img" or image.resolve().parent!=staging.resolve():
        raise ValueError("Choose a new .img in the staging folder")
    if image.exists():
        raise FileExistsError(image)
    from pyfatfs.PyFat import PyFat
    from pyfatfs.PyFatFS import PyFatFS
    with image.open("xb") as dest:
        dest.truncate(size)
    fat=PyFat()
    # pyfatfs stores the volume directory entry using a short name.
    fat.mkfs(str(image),fat_type=PyFat.FAT_TYPE_FAT16,size=size,label="OFFICETE")
    fat.close()
    with PyFatFS(str(image)) as disk:
        for name,data in files.items():
            disk.writebytes(name,data)
    with PyFatFS(str(image),read_only=True) as disk:
        for name,data in files.items():
            if disk.readbytes(name)!=data:
                raise ValueError("Read-back mismatch on "+name)
            print(name,sha256(data).hexdigest())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    args=parser.parse_args()
    build(args.image.parent,args.image)
