# GetHere Sandbox Hardware Protocol Guide

You are running inside an isolated, offline sandbox connected to a live **vanilla Minecraft Java Edition** client.
No game APIs, internal state readers, or prebuilt gameplay skills are provided.
You perceive the world only through raw screen pixels and 48 kHz stereo audio, and act only through native keyboard and mouse events.

## 1. Exposed Interfaces (`/run/gethere/ipc/`)

| Path | Mode | Description |
| --- | --- | --- |
| `/run/gethere/ipc/fb.shm` | Read-only `mmap` | `1280x720` BGRA8888 4-slot lock-free ring buffer (60 Hz) |
| `/run/gethere/ipc/audio.shm` | Read-only `mmap` | `48000 Hz` 2-ch interleaved `S16LE` stereo 5s ring buffer |
| `/run/gethere/ipc/input.sock` | Write-only Unix socket | Native keyboard & mouse events (JSON-Lines) |
| `/run/gethere/ipc/llm.sock` | HTTP over Unix socket | LLM API proxy (if running an internal model loop) |

On Linux Native, `GETHERE_INPUT_FD` supplies an already connected input stream in place of `input.sock`. The Python client and Rust template use it automatically. A Python subprocess that needs input must inherit it via `pass_fds=(int(os.environ["GETHERE_INPUT_FD"]),)` when set. There is no `llm.sock` on this backend.

## 2. Frame Buffer Header (`fb.shm`, offset `0`, 128 bytes)

Little-endian fields (`<8I8Q`):
- `magic` (`0x47484642`), `version` (`1`), `width` (`1280`), `height` (`720`), `stride` (`5120`), `slot_count` (`4`), `pixel_format` (`1=BGRA8888`), `reserved0`
- `write_seq`, `active_slot` (`0..3`), `new_frame_seq`, `pixel_hash`, `host_mono_ns`, `wall_elapsed_ms`, `wall_budget_ms`, `last_new_dt_us`
- Pixel bytes for `slot` start at `128 + slot * width * height * 4`.

## 3. Stereo Audio Header (`audio.shm`, offset `0`, 128 bytes)

Little-endian fields (`<6I2f8Q`):
- `magic` (`0x47484155`), `version` (`1`), `sample_rate` (`48000`), `channels` (`2`), `sample_format` (`1=S16LE`), `ring_frames` (`240000`)
- `rms_left`, `rms_right` (`float32`, recent ~20 ms loudness)
- `total_frames`, `host_mono_ns`, `underrun_count`, `reserved[5]`
- Stereo `int16` pairs `(L, R)` start at offset `128` (`frame_idx % ring_frames`).

## 4. Native Input Protocol (`input.sock`, JSON-Lines)

Send one JSON object per line (`\n`-terminated); receive `{"ok":true,"ts_ns":...}\n`:
- `{"op":"key","code":"w","down":true}` (keys: `a-z`, `0-9`, `space`, `shift`, `ctrl`, `esc`, `tab`, `enter`, `backspace`, `up/down/left/right`, `f1/f2/f3/f5`)
- `{"op":"mouse_button","btn":"left","down":true}` (`left`, `middle`, `right`)
- `{"op":"mouse_move_rel","dx":15,"dy":0}` (3D view rotation)
- `{"op":"mouse_move_abs","x":640,"y":360}` (GUI cursor movement)
- `{"op":"mouse_scroll","delta":1}` (hotbar scroll)
- `{"op":"release_all"}` / `{"op":"ping"}`

## 5. Offline Toolchain (`/opt/toolchain`)

- **Rust**: copy `/opt/sandbox_kit/rust_template` to a writable directory and run `cargo build --release --offline` there.
- **C/C++**: `gcc` / `g++`
- **Python 3**: `/opt/venv/bin/python3` (`numpy`, `pillow`, `opencv-python-headless`, `scipy`)

The Python device client is at `/opt/sandbox_kit/python/gethere_client.py`.
