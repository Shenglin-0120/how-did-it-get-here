use memmap2::MmapOptions;
use serde_json::json;
use std::fs::File;
use std::io::{BufRead, BufReader, Write};
use std::os::fd::{FromRawFd, RawFd};
use std::os::unix::net::UnixStream;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let ipc_dir = std::env::var("GETHERE_IPC_DIR").unwrap_or_else(|_| "/run/gethere/ipc".into());

    // 1. Read-only mmap fb.shm
    let fb_file = File::open(format!("{ipc_dir}/fb.shm"))?;
    let fb_mm = unsafe { MmapOptions::new().map(&fb_file)? };
    let magic = u32::from_le_bytes(fb_mm[0..4].try_into()?);
    let width = u32::from_le_bytes(fb_mm[8..12].try_into()?);
    let height = u32::from_le_bytes(fb_mm[12..16].try_into()?);
    let write_seq = u64::from_le_bytes(fb_mm[32..40].try_into()?);
    let new_seq = u64::from_le_bytes(fb_mm[48..56].try_into()?);

    // 2. Read-only mmap audio.shm (if present)
    let mut audio_frames: u64 = 0;
    let mut rms_l: f32 = 0.0;
    let mut rms_r: f32 = 0.0;
    if let Ok(af) = File::open(format!("{ipc_dir}/audio.shm")) {
        let amm = unsafe { MmapOptions::new().map(&af)? };
        rms_l = f32::from_le_bytes(amm[24..28].try_into()?);
        rms_r = f32::from_le_bytes(amm[28..32].try_into()?);
        audio_frames = u64::from_le_bytes(amm[32..40].try_into()?);
    }

    // 3. Ping input.sock
    let mut sock = match std::env::var_os("GETHERE_INPUT_FD") {
        Some(value) => {
            let fd: RawFd = value.to_str().ok_or("invalid input fd")?.parse()?;
            if fd < 3 {
                return Err("invalid input fd".into());
            }
            // Native transfers ownership of a connected stream to this process.
            unsafe { UnixStream::from_raw_fd(fd) }
        }
        None => UnixStream::connect(format!("{ipc_dir}/input.sock"))?,
    };
    writeln!(sock, "{}", json!({"op": "ping"}))?;
    sock.flush()?;
    let mut reader = BufReader::new(sock);
    let mut line = String::new();
    reader.read_line(&mut line)?;

    println!(
        "RUST_SANDBOX_OK fb_magic=0x{magic:08x} {width}x{height} write_seq={write_seq} new_seq={new_seq} audio_frames={audio_frames} rms=({rms_l:.4},{rms_r:.4}) ping={}",
        line.trim()
    );
    Ok(())
}
