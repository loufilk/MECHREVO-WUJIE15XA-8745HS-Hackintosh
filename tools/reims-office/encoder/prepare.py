"""Stage the experimental Windows 780M H.264 route in a new, pinned Reims source tree."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile

REV = "d06718de7bf23fa45668bd84c056a1ec6045c893"
TAR_HASH = "4d7fb0efce84cb2f0a35a2173432d229357f48d0051e808aa8803c8dc9748c7c"
VA_HASH = "34b7ba24def070aea664803bcda7403ca91dbab3a526e168a6c7ce58a3850482"
ENC_HASH = "afb4f21c3d0126c8c578482e892f69e8fbcea021035506510c38c3419af36317"
M2V = "be289d6d80ebe0f837402283ef1805ba4ab09677"
M2V_HASH = "28bb1e456dc39261a31c2ea3e12c7cd8a75cda855ce3cda536911b487c1c463e"


def verify(path, digest):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != digest:
            raise ValueError("Unexpected input " + path.name)


def change(path, edits):
    text = path.read_text(encoding="utf8")
    for before, after in edits:
        if text.count(before) != 1:
            raise ValueError("Unexpected source layout in " + path.name)
        text = text.replace(before, after)
    path.write_text(text, encoding="utf8", newline="\n")


def unpack(archive, target, prefix, digest):
    verify(archive, digest)
    target.mkdir(exist_ok=False)
    with tarfile.open(archive, "r|gz") as tar:
        for item in tar:
            if not item.isfile():
                continue
            if not item.name.startswith(prefix+"/"):
                raise ValueError("Unexpected archive path")
            item.name = item.name.split("/", 1)[1]
            tar.extract(item, target, filter="data")


def stage(archive, target, metal=None):
    unpack(archive, target, f"reims-vgpu-{REV}", TAR_HASH)
    if metal:
        unpack(metal, target.parent/"m2v", f"metal2vulkan-{M2V}", M2V_HASH)
        change(target/"Cargo.toml", [
            (pkg+' = { git = "https://github.com/steelbrain/metal2vulkan", rev = "'+M2V+'" }',
             pkg+' = { path = "../m2v/crates/'+pkg+'" }')
            for pkg in ("metal2vulkan", "metal2vulkan-runtime")
        ])
    gfx = target/"crates/reims-vgpu/src/graphics"
    va, enc = gfx/"vaapi.rs", gfx/"vaapi/encode.rs"
    verify(va, VA_HASH)
    verify(enc, ENC_HASH)
    shutil.copyfile(Path(__file__).with_name("win_h264.rs"), gfx/"vaapi/win_h264.rs")
    shutil.copyfile(Path(__file__).with_name("win_h264_test.rs"),
                    gfx/"vaapi/encode/win_h264_test.rs")
    change(va, [
        ('mod encode;', 'mod encode;\n#[cfg(windows)]\nmod win_h264;'),
        ('        encodes: false,', '        encodes: win_h264::requested(),'),
        ('            encoder_support(&display).into()', '''            #[cfg(windows)]
            let available = win_h264::offers(&display);
            #[cfg(not(windows))]
            let available = encoder_support(&display);
            available.into()'''),
        ('TargetCodec, TargetFor, VideoEncoder, Vp9Decoder, encoder_support,',
         'TargetCodec, TargetFor, VideoEncoder, Vp9Decoder,'),
        ('use reims_vgpu_video::codec::encode::InputFormat;',
         '''use reims_vgpu_video::codec::encode::InputFormat;
#[cfg(not(windows))]
use reims_vgpu_video::vaapi::encoder_support;'''),
        ('/// decoded into its cache ([\u0060CachedReferences::Apart\u0060]), and no encoder is answered: rt imports',
         '/// decoded into its cache ([\u0060CachedReferences::Apart\u0060]). Opt-in H.264 uses CPU uploads. rt imports'),
    ])
    change(enc, [
        ('    #[cfg(test)]\n    #[cfg(unix)]\n    fn finish_from_host(',
         '    #[cfg(test)]\n    #[cfg(any(unix, windows))]\n    fn finish_from_host('),
        ('#[cfg(test)]\n#[cfg(unix)]\nmod tests;',
         '#[cfg(all(test, windows))]\nmod win_h264_test;\n\n#[cfg(test)]\n#[cfg(unix)]\nmod tests;'),
        ('    quality_said: bool,\n    /// The makes', '''    quality_said: bool,
    #[cfg(windows)]
    _timer: Option<super::win_h264::Timer>,
    /// The makes'''),
        ('                quality_said: false,\n                #[cfg(test)]', '''                quality_said: false,
                #[cfg(windows)]
                _timer: if super::win_h264::requested() {
                    super::win_h264::Timer::request()
                } else {
                    None
                },
                #[cfg(test)]''')
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--metal", type=Path, help="Pinned metal2vulkan source archive")
    args = parser.parse_args()
    stage(args.archive, args.target, args.metal)
