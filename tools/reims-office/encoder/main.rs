use reims_vgpu_video::{
    codec::encode::{EncoderSettings, InputFrame, Plane, Profile},
    core::runtime::StdRuntime,
    vaapi::{Display, VideoEncoder},
};
use std::fs::File;
use std::io::{BufWriter,Write};
use std::path::Path;
use std::time::Instant;

const COUNT: u64 = 180;
type Result<T> = std::result::Result<T,Box<dyn std::error::Error>>;

mod win_h264;

fn main() -> Result<()> {
    let luid = std::env::var("OFFICE_ADAPTER")?.parse::<u64>()?.to_le_bytes();
    let display = Display::open_adapter(Some(luid), StdRuntime::shared())?;
    println!("Adapter: {}",display.vendor());
    if !display.vendor().contains("780M") { return Err("wrong device".into()); }
    let folder=std::env::args_os().nth(1).ok_or("new output folder required")?;
    let directory=Path::new(&folder);
    std::fs::create_dir(directory)?;
    let fine=std::env::args_os().nth(2).as_deref()==Some(std::ffi::OsStr::new("--fine"));
    let _timer=if fine {Some(win_h264::Timer::request().ok_or("1ms request failed")?)} else {None};
    println!("1ms request: {fine}");
    for p in [Profile::H264ConstrainedBaseline,Profile::H264Main,Profile::H264High] {
        if !win_h264::offers(&display).iter().any(|s| s.profile==p) {
            return Err("missing H.264 profile".into());
        }
        for h in [720u32,1080] {
            probe(&display, directory, p, h)?;
        }
    }
    Ok(())
}

fn probe(display:&Display, directory:&Path, profile:Profile,h:u32) -> Result<()> {
    let w=h*16/9;
    let mut settings=EncoderSettings::new(profile,w,h);
    // Same no-reorder contract as the x86-64 host encoder.
    settings.timescale=30;
    settings.allow_frame_reordering=false;
    settings.max_frame_delay=Some(0);
    settings.b_frames=Some(0);
    let mut encoder=VideoEncoder::new(display,settings)?;
    let stride=w as usize;
    let mut luma=vec![0x40; stride*h as usize];
    let chroma=vec![0x80; luma.len()/2];
    let mut frames=Vec::new();
    let mut latencies=Vec::new();
    let mut config=None;
    let start=Instant::now();
    for id in 0..COUNT {
        for (y,row) in luma.chunks_exact_mut(stride).enumerate() {
            row.fill(32+(((y as u64+id*3)/10)%100) as u8);
            let left=(id as usize*12)%(stride-160);
            row[left..left+160].fill(225);
        }
        let source=InputFrame{
            planes:[Plane{data:&luma,bytes_per_row:stride},Plane{data:&chroma,bytes_per_row:stride}],
            pts:id as i64,duration:1,force_key_frame:false,id,
        };
        let sent=Instant::now();
        let mut out=encoder.encode(&source)?;
        latencies.push(sent.elapsed().as_secs_f64()*1000.0);
        if out.len()!=1 { return Err("expected one synchronous result".into()); }
        let sample=out.pop().unwrap().map_err(|e|format!("frame {}: {:?}",e.id,e.error))?;
        if sample.data.is_empty() || sample.id!=id { return Err("wrong sample".into()); }
        if id==0 {
            if !sample.is_sync { return Err("missing initial IDR".into()); }
            config=Some(encoder.configuration());
        }
        frames.push(sample.data);
    }
    if !encoder.flush().is_empty(){ return Err("unexpected delayed frames".into()); }
    let elapsed=start.elapsed().as_secs_f64();
    latencies.sort_by(f64::total_cmp);
    println!("{profile:?} {w}x{h} frames={COUNT} fps={:.2} p95_ms={:.3} max_ms={:.3}",
             COUNT as f64/elapsed,latencies[170],latencies[179]);
    let file=File::create_new(directory.join(format!("{profile:?}-{h}.avcc")))?;
    let mut out=BufWriter::new(file);
    for data in std::iter::once(&*config.ok_or("missing configuration")?).chain(frames.iter().map(Vec::as_slice)){
        out.write_all(&u32::try_from(data.len())?.to_le_bytes())?;
        out.write_all(data)?;
    }
    out.flush()?;
    Ok(())
}
