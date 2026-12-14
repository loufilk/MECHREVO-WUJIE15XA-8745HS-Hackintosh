//! Opt-in 780M H.264 upload route, with a matched Windows timer request per live session.
use reims_vgpu_video::codec::encode::Profile;
use reims_vgpu_video::vaapi::{Display, EncoderSupport, encoder_support};

pub(crate) fn requested() -> bool {
    std::env::var_os("REIMS_LAB_780M_H264").as_deref() == Some(std::ffi::OsStr::new("1"))
}

pub(crate) fn offers(display: &Display) -> Vec<EncoderSupport> {
    if !requested() || !display.vendor().contains("D3D12 (AMD Radeon 780M Graphics)") {
        return Vec::new();
    }
    encoder_support(display)
        .into_iter()
        .filter(|s| matches!(s.profile,
            Profile::H264ConstrainedBaseline | Profile::H264Main | Profile::H264High))
        .collect()
}

#[link(name = "winmm")]
unsafe extern "system" {
    fn timeBeginPeriod(period: u32) -> u32;
    fn timeEndPeriod(period: u32) -> u32;
}

pub(crate) struct Timer(());

impl Timer {
    pub(crate) fn request() -> Option<Self> {
        // SAFETY: winmm takes an integer, with one guard per successful request.
        if unsafe { timeBeginPeriod(1) } == 0 {
            Some(Self(()))
        } else {
            None
        }
    }
}

impl Drop for Timer {
    fn drop(&mut self) {
        // SAFETY: one matching successful 1 ms request, on Windows 11.
        let _ = unsafe { timeEndPeriod(1) };
    }
}
