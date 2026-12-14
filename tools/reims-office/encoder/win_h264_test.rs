//! Manual test of the host session and x86 Annex-B packaging with 780M VA-API.
//! Requires the opt-in flag and an output directory for synthetic samples.
use super::*;
use reims_vgpu_video::core::runtime::StdRuntime;
use reims_vgpu_vulkan::RtPlatform;
use std::io::Write;

#[test]
#[ignore = "requires the pinned Windows 780M video driver and explicit test environment"]
fn office_780m_annex_b() {
    let adapter = std::env::var("OFFICE_ADAPTER").unwrap().parse::<u64>().unwrap();
    let display = Display::open_adapter(Some(adapter.to_le_bytes()), StdRuntime::shared()).unwrap();
    let directory = std::path::PathBuf::from(std::env::var_os("OFFICE_SAMPLES").unwrap());
    let supports: Arc<[EncoderSupport]> = super::super::win_h264::offers(&display).into();
    assert_eq!(supports.len(), 3);
    let entries = encode_caps_of(&supports, &display.capabilities().unwrap());
    assert_eq!(entries.len(), 1);
    let entry = &entries[0];
    assert_eq!(entry.codec, RGFX_VIDEO_CODEC_H264);
    assert_eq!(entry.formats, RGFX_VIDEO_FORMAT_NV12);
    let caps = encode_caps(entry, &supports);
    assert_ne!(caps.rate_controls & (1 << RGFX_VIDEO_RATE_CQP), 0);
    for profile in [RGFX_VIDEO_H264_BASELINE, RGFX_VIDEO_H264_MAIN, RGFX_VIDEO_H264_HIGH] {
        assert_ne!(entry.profiles & profile, 0);
        for (w,h) in [(1280,720),(1920,1080)] {
            let settings = RgfxVideoEncodeSettings {
                width: w, height: h, format: RGFX_VIDEO_FORMAT_NV12, profile,
                rate_control: RGFX_VIDEO_RATE_CQP, qp_i: 26, qp_p: 28, qp_b: 30,
                frame_rate_num: 30, frame_rate_den: 1,
                ..RgfxVideoEncodeSettings::default()
            };
            let encoder = VaEncoder::<RtPlatform>::new(
                &display, entry.codec, Arc::clone(&supports), entry, &caps,
                Err("Windows uses the host upload path".to_owned()),
            );
            HostEncoder::<RtPlatform>::check(&encoder, &settings).unwrap();
            let mut file = std::fs::File::create_new(
                directory.join(format!("profile-{profile}-{h}.h264"))
            ).unwrap();
            let stride = w as usize;
            let mut luma = vec![48u8; stride*h as usize];
            let chroma = vec![128u8; luma.len()/2];
            for i in 0..61 {
                let offset = (12*i) as usize;
                for row in luma.chunks_exact_mut(stride) {
                    row.fill(48);
                    row[offset..offset+160].fill(225);
                }
                let plane = |data: &[u8]| SourcePlane {
                    at:data.as_ptr(), row_bytes:stride, bytes_per_row:stride, rows:data.len()/stride
                };
                let source = EncodeSource {
                    width:w, height:h, luma:plane(&luma), chroma:plane(&chroma)
                };
                let frame = encoder.frame(EncodeFrame {
                    settings:(i==0).then_some(settings), frame_index:i,
                    force_keyframe:false, in_place:false,
                });
                let mut bytes = vec![0u8; if i==4 {16} else {1<<20}];
                let result = frame.finish_from_host(&source, &mut bytes).unwrap();
                assert_eq!(result.frame_index, i);
                assert_eq!(result.overflow, i==4);
                if result.overflow { continue; }
                if i==0 || i==5 {
                    assert!(result.keyframe && result.parameter_sets);
                }
                let packet = &bytes[..result.size as usize];
                assert!(packet.starts_with(&[0,0,0,1]));
                file.write_all(packet).unwrap();
            }
            println!("H264 profile {profile} {w}x{h}: 60 samples plus one intentional overflow");
        }
    }
}
