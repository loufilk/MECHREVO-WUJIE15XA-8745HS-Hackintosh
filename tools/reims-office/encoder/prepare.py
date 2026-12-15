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
DISPLAY_HASH = "ae0849494a0d8dfbb09052258cd5fd9a89c9fe9f61bd7217b0c8919f277fa106"
ACCELERATOR_HASH = "14937c2a68095e31d54149853abac1c5af76929c3c388e199d966faa9b282340"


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


def video_changes(target):
    base = target/'crates/reims-vgpu-video/src/vaapi/va'
    display, accel = base/'display.rs', base/'encoder/accelerator.rs'
    verify(display, DISPLAY_HASH)
    verify(accel, ACCELERATOR_HASH)
    change(display, [('    pub fn vendor(&self) -> &str {\n        &self.inner.vendor\n    }',
                      '''    pub fn vendor(&self) -> &str {
        &self.inner.vendor
    }

    /// The pinned VA-on-D3D12 build that waits for the input upload.
    #[cfg(windows)]
    pub fn office_fenced_780m(&self) -> bool {
        self.vendor() == "Mesa Gallium driver 26.3.2 for D3D12 (AMD Radeon 780M Graphics) [office-fence-1]"
            && std::env::var_os("REIMS_LAB_780M_H264").as_deref() == Some(std::ffi::OsStr::new("1"))
    }''')])
    change(accel, [
        ('            KEPT.lock().push((self.display.path().to_owned(), session));',
         '''            // The radeonsi VCN workaround holds one live session across encoders.
            // On Windows that prevents the last-context teardown queue from draining.
            // Release through the usual Session and Display teardown order on VA-on-12.
            #[cfg(windows)]
            if self.display.office_fenced_780m() {
                return;
            }
            KEPT.lock().push((self.display.path().to_owned(), session));'''),
        ('        if let Some(method) = self.forced_upload {',
         '''        #[cfg(windows)]
        if self.display.office_fenced_780m() {
            uploader.force(UploadMethod::Derive);
        }
        if let Some(method) = self.forced_upload {'''),
        ('    wait::wait_for(display, Work::Buffer(buffer), deadline, "an encode in time")?;',
         '''    #[cfg(windows)]
    let event = if display.office_fenced_780m() {
        let remaining = deadline.saturating_duration_since(display.runtime().now());
        let ns = remaining.as_nanos().min(32_000_000) as u64;
        if ns >= 1_000_000 {
            let status = display.wait_call_by(
                deadline,
                "the encoder completion event",
                // SAFETY: this session owns the coded buffer. A late call keeps
                // the session through Work::Calls and the normal stall path.
                move |raw| unsafe { enc::vaSyncBuffer(raw, buffer, ns) },
                |_, _| {},
            )?;
            if status == ffi::VA_STATUS_ERROR_TIMEDOUT {
                false
            } else {
                check("vaSyncBuffer", status)?;
                true
            }
        } else {
            false
        }
    } else {
        false
    };
    #[cfg(not(windows))]
    let event = false;
    if !event {
        wait::wait_for(display, Work::Buffer(buffer), deadline, "an encode in time")?;
    }'''),
    ])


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
    video_changes(target)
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
