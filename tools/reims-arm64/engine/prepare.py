"""Apply the local reims-ctl source change to the pinned upstream release."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile

COMMIT = "d06718de7bf23fa45668bd84c056a1ec6045c893"
SOURCE_HASH = "4d7fb0efce84cb2f0a35a2173432d229357f48d0051e808aa8803c8dc9748c7c"
QEMU_RS_HASH = "f6eab2e6cfc6b43d334a092de1be1de9ead890fbba719ec3d05b400f903c3523"


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Pinned source mismatch")
    return source.replace(old, new)


def stock_module(bundle):
    """Read only the release's public driver object from a newc archive."""
    raw = bundle.read_bytes()
    pos = 0
    while raw[pos:pos+6] == b"070701":
        size = int(raw[pos+54:pos+62], 16)
        n = int(raw[pos+94:pos+102], 16)
        name = raw[pos+110:pos+109+n]
        pos = (pos + 110 + n + 3) & ~3
        if name == b"Drivers/ReimsGraphics.elf":
            module = raw[pos:pos+size]
            if hashlib.sha256(module).hexdigest() != (
                    "5cffb52072d2b8ae080aa15df2e306ef1facf266dce27cf039b56ddfd519bb67"):
                raise ValueError("Expected the original Windows d06718d driver module")
            return module
        pos = (pos + size + 3) & ~3
    raise ValueError("Driver missing from release bundle")


def prepare(archive, dest, bundle=None):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError("Reims source archive hash mismatch")
    dest.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive, mode="r|gz") as tar:
        for item in tar:
            if not item.isfile():
                continue
            if not item.name.startswith(f"reims-vgpu-{COMMIT}/"):
                raise ValueError("Unexpected archive prefix")
            item.name = item.name.split("/", 1)[1]
            tar.extract(item, dest, filter="data")

    crate = dest / "crates/reims-ctl"
    qemu = crate / "src/qemu.rs"
    if hashlib.sha256(qemu.read_bytes()).hexdigest() != QEMU_RS_HASH:
        raise ValueError("Unexpected qemu.rs")
    source = qemu.read_text(encoding="utf8")
    hook = 'use crate::host::{Host, Os, Profile};'
    source = replace_once(source, hook, '#[path = "tcg_cache.rs"]\nmod tcg_cache;\n\n' + hook)
    source = replace_once(source, '    push(&["-accel", c.profile.accel_arg(ctx.host)]);',
                          '''    let requested = std::env::var("REIMS_CTL_TCG_CACHE_MIB").ok();
    let accel = tcg_cache::arg(
        c.profile.accel_arg(ctx.host),
        ctx.host.os == Os::Windows,
        &c.extra_args,
        requested.as_deref(),
    )?;
    push(&["-accel", &accel]);''')
    qemu.write_text(source, encoding="utf8", newline="\n")
    shutil.copyfile(Path(__file__).with_name("tcg_cache.rs"), qemu.with_name("tcg_cache.rs"))
    if bundle:
        # Control the firmware variable in comparisons with the stock build.
        (dest / "firmware/ambrosia/lab-stock.elf").write_bytes(stock_module(bundle))
        build = crate / "build.rs"
        entry = 'fn build_module(fw: &Path, wire: &Path, out: &Path) -> Result<PathBuf, String> {'
        source = replace_once(build.read_text(encoding="utf8"), entry, entry + '''
    let stock = fw.join("lab-stock.elf");
    println!("cargo::rerun-if-changed={}", stock.display());
    if stock.is_file() {
        return Ok(stock);
    }''')
        build.write_text(source, encoding="utf8", newline="\n")
    return crate / "Cargo.toml"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--stock", type=Path, help="Original Config-*.cpio from this pinned build")
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    manifest = prepare(args.archive.resolve(), args.dest.resolve(), args.stock)
    print(manifest)
    if args.build:
        flags = ["--release", "--locked", "--manifest-path", str(manifest)]
        for test in ("tcg_cache", "arm64_vm_on_windows_uses_tcg_and_section_ram"):
            subprocess.run(["cargo", "test", *flags, test], check=True)
        subprocess.run(["cargo", "build", *flags], check=True)
