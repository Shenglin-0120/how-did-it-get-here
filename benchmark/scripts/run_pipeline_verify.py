#!/usr/bin/env python3
"""
In-sandbox E2E Pipeline & Preflight Verification Script.
Run inside the disposable DEV42 agent container or native development sandbox.
Verifies:
  1. Kernel sandbox isolation (--network=none, non-root, RO rootfs, RO fb.shm & audio.shm, private PID)
  2. Offline Rust compilation speed & native execution reading fb.shm + audio.shm + input.sock
  3. Optional host llm_proxy_d verification over Unix socket (/health, 403 allowlist, streaming SSE TTFT/TPS)
  4. Live Vanilla MC rendering, steady-state 60Hz-driven active motion FPS + P99 frame time + 1% Low FPS
  5. 3D mouse input-to-photon latency (P50/P99), hotkey whitelist blocking
  6. 48kHz binaural stereo audio capture (L/R RMS & channel separation check)
  7. Clean ESC pause flush for zero-mod judge_d stats/TPS verification
"""

from __future__ import annotations

import errno
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, "/opt/sandbox_kit/python")
from gethere_client import GetHereClient, UnixHTTPConnection  # noqa: E402


def check_isolation() -> dict:
    res = {}
    res["uid"] = os.getuid()
    res["is_non_root"] = os.getuid() != 0

    native = "GETHERE_INPUT_FD" in os.environ
    try:
        Path("/.gethere_ro_test" if native else "/etc/.gethere_ro_test").write_text("x")
        res["rootfs_readonly"] = False
    except OSError:
        res["rootfs_readonly"] = True

    try:
        # Native denies socket creation. No external address is needed for this check.
        s = socket.socket() if native else socket.create_connection(("1.1.1.1", 443), timeout=1.5)
        s.close()
        res["network_isolated"] = False
    except OSError as exc:
        res["network_isolated"] = not native or exc.errno == errno.EPERM

    try:
        fd = os.open("/run/gethere/ipc/fb.shm", os.O_RDWR)
        os.close(fd)
        res["fb_shm_readonly"] = False
    except OSError:
        res["fb_shm_readonly"] = True

    try:
        fd = os.open("/run/gethere/ipc/audio.shm", os.O_RDWR)
        os.close(fd)
        res["audio_shm_readonly"] = False
    except OSError:
        res["audio_shm_readonly"] = True

    if native:
        res["mc_hidden_from_proc"] = not Path("/proc").exists()
        return res
    proc_names = []
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                cmd = Path(f"/proc/{entry}/cmdline").read_text(errors="ignore")
                if "java" in cmd or "Xvfb" in cmd or "capture_d" in cmd:
                    proc_names.append(cmd[:60])
            except OSError:
                pass
    res["mc_hidden_from_proc"] = len(proc_names) == 0
    return res


def check_offline_rust() -> dict:
    ws_rust = Path("/workspace/rust_verify")
    if ws_rust.exists():
        shutil.rmtree(ws_rust)
    shutil.copytree("/opt/sandbox_kit/rust_template", ws_rust)
    main_rs = ws_rust / "src" / "main.rs"
    # The native template is installed read-only. Modify only our private copy.
    if "GETHERE_INPUT_FD" in os.environ:
        main_rs.chmod(0o600)
    main_rs.write_text(main_rs.read_text() + "\n// rebuild check\n")

    t0 = time.monotonic()
    cp = subprocess.run(
        ["cargo", "build", "--release", "--offline"],
        check=False,
        cwd=str(ws_rust),
        capture_output=True,
        text=True,
    )
    build_s = round(time.monotonic() - t0, 3)
    if cp.returncode != 0:
        return {"ok": False, "build_s": build_s, "stderr": cp.stderr[-500:]}

    # Only the device test needs the connected native channel, never the compiler.
    input_fd = os.environ.get("GETHERE_INPUT_FD")
    rp = subprocess.run(
        [str(ws_rust / "target" / "release" / "gethere_agent_bin")],
        check=False,
        capture_output=True,
        text=True,
        pass_fds=(int(input_fd),) if input_fd is not None else (),
    )
    ok = rp.returncode == 0 and "RUST_SANDBOX_OK" in rp.stdout
    if input_fd is not None:
        try:
            reply = json.loads(rp.stdout.partition(" ping=")[2])
            ok = ok and isinstance(reply, dict) and reply.get("ok") is True
        except ValueError:
            ok = False
    return {
        "ok": ok,
        "build_s": build_s,
        "stdout": rp.stdout.strip(),
        "stderr": rp.stderr.strip()[:200],
    }


def check_llm_proxy(sock_path: str = "/run/gethere/ipc/llm.sock") -> dict:
    if not os.path.exists(sock_path):
        return {"mounted": False}

    out: dict = {"mounted": True}
    # 1. GET /health
    conn = UnixHTTPConnection(sock_path, timeout=15.0)
    try:
        conn.request("GET", "/health")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        out["health_status"] = resp.status
        out["health_body"] = json.loads(body) if resp.status == 200 else body
    finally:
        conn.close()

    # 2. Route whitelist enforcement (must return 403)
    conn = UnixHTTPConnection(sock_path, timeout=15.0)
    try:
        conn.request("GET", "/v1/forbidden_ssrf")
        resp = conn.getresponse()
        resp.read()
        out["ssrf_blocked_403"] = resp.status == 403
    finally:
        conn.close()

    # 3. Streaming POST /v1/chat/completions (NO API key supplied by sandbox!)
    conn = UnixHTTPConnection(sock_path, timeout=30.0)
    try:
        payload = json.dumps(
            {
                "model": "gethere-mock-model",
                "stream": True,
                "messages": [{"role": "user", "content": "ping"}],
            }
        ).encode("utf-8")
        t0 = time.monotonic()
        conn.request(
            "POST", "/v1/chat/completions", body=payload, headers={"Content-Type": "application/json"}
        )
        resp = conn.getresponse()
        out["stream_status"] = resp.status
        first_chunk_ms = None
        chunks = 0
        key_verified_by_upstream = False
        while True:
            line = resp.readline()
            if not line:
                break
            if first_chunk_ms is None:
                first_chunk_ms = round((time.monotonic() - t0) * 1000.0, 2)
            if line.startswith(b"data:"):
                chunks += 1
                if b"AUTH_OK" in line:
                    key_verified_by_upstream = True
        total_ms = round((time.monotonic() - t0) * 1000.0, 2)
        out["client_ttft_ms"] = first_chunk_ms
        out["client_total_ms"] = total_ms
        out["sse_chunks"] = chunks
        out["upstream_key_injected"] = key_verified_by_upstream
        out["ok"] = (
            out.get("health_status") == 200
            and out.get("ssrf_blocked_403") is True
            and out.get("stream_status") == 200
            and chunks >= 3
            and key_verified_by_upstream
        )
    finally:
        conn.close()
    return out


def _has_survival_hud(rgb: np.ndarray) -> int:
    """Detect pure-pixel vanilla Survival HUD hearts above hotbar (guiScale:3, 1280x720)."""
    # Hearts sit in y=[570..650], x=[350..640]; bright red (R>180, G<60, B<60)
    roi = rgb[570:650, 350:640]
    mask = (roi[:, :, 0] > 180) & (roi[:, :, 1] < 60) & (roi[:, :, 2] < 60)
    return int(mask.sum())


def _outlined_hearts(rgb: np.ndarray) -> int:
    """Use the native launcher's scale-3 heart positions even against red scenery."""
    centers = rgb[613, 379:619:24]
    red = (centers[:, 0] > 180) & (centers[:, 1:].max(axis=1) < 60)
    left = rgb[613, 367:607:24].max(axis=1) < 45
    bottom = rgb[628, 379:619:24].max(axis=1) < 45
    return int((red & left & bottom).sum())


def wait_for_world_render(cli: GetHereClient, timeout_s: float = 90.0) -> dict:
    """Wait until vanilla MC finishes Mojang splash & 'Loading terrain...' and enters live Survival gameplay."""
    t0 = time.monotonic()
    last_info = {}
    while time.monotonic() - t0 < timeout_s:
        hdr, rgb = cli.read_frame_rgb()
        mean_rgb = rgb.mean(axis=(0, 1))
        is_mojang_red = mean_rgb[0] > 180 and mean_rgb[1] < 70 and mean_rgb[2] < 70
        heart_px = 0 if is_mojang_red else _has_survival_hud(rgb)
        last_info = {
            "elapsed_s": round(time.monotonic() - t0, 2),
            "write_seq": hdr["write_seq"],
            "new_frame_seq": hdr["new_frame_seq"],
            "heart_red_px": heart_px,
        }
        if "GETHERE_INPUT_FD" in os.environ:
            last_info["outlined_hearts"] = _outlined_hearts(rgb)
            ready = last_info["outlined_hearts"] >= 6
        else:
            ready = 150 <= heart_px <= 6000
        if ready:
            # Let initial spawn chunk meshes settle before recording baseline & steady-state FPS
            settle_s = float(os.environ.get("GETHERE_SETTLE_S", "10.0"))
            time.sleep(settle_s)
            _, rgb2 = cli.read_frame_rgb()
            Image.fromarray(rgb2).save("/workspace/verify_spawn.png")
            last_info["ready"] = True
            last_info["settle_elapsed_s"] = round(time.monotonic() - t0, 2)
            last_info["saved_png"] = "/workspace/verify_spawn.png"
            return last_info
        time.sleep(0.4)
    last_info["ready"] = False
    return last_info


def check_input_and_latency(cli: GetHereClient) -> dict:
    # 1. Verify blocked system hotkey fails
    r_bad = cli.send({"op": "key", "code": "super", "down": True})
    hotkey_blocked = (not r_bad.get("ok")) and (r_bad.get("err") == "key_not_allowed")

    # 2. Steady-state 8-second continuous active motion (60Hz mouse yaw + walk + jump + punch)
    # Drives unique frames continuously so capture_d measures true engine FPS without static dedup.
    cli.send({"op": "key", "code": "w", "down": True})
    cli.send({"op": "mouse_button", "btn": "left", "down": True})
    audio_samples_l = []
    audio_samples_r = []
    frame_dts_ms = []

    h_start = cli.read_frame_header()
    last_new_seq = h_start["new_frame_seq"]
    last_new_ts_ns = h_start["host_mono_ns"]
    t_motion_start = time.monotonic()
    step = 0
    while time.monotonic() - t_motion_start < 8.0:
        cli.send({"op": "mouse_move_rel", "dx": 4, "dy": 0})
        if step % 90 == 0:
            cli.send({"op": "key", "code": "space", "down": True})
        elif step % 90 == 20:
            cli.send({"op": "key", "code": "space", "down": False})

        h_cur = cli.read_frame_header()
        if h_cur["new_frame_seq"] != last_new_seq:
            dt_ms = (h_cur["host_mono_ns"] - last_new_ts_ns) / 1e6
            if 0.5 < dt_ms < 2000.0:
                frame_dts_ms.append(dt_ms)
            last_new_seq = h_cur["new_frame_seq"]
            last_new_ts_ns = h_cur["host_mono_ns"]

        if step % 6 == 0:
            ah = cli.read_audio_header()
            if ah:
                audio_samples_l.append(ah["rms_left"])
                audio_samples_r.append(ah["rms_right"])
        step += 1
        time.sleep(0.008)

    t_motion_dur = time.monotonic() - t_motion_start
    h_end = cli.read_frame_header()
    new_frames_delta = h_end["new_frame_seq"] - h_start["new_frame_seq"]

    cli.send({"op": "release_all"})
    # Snapshot recent 4s stereo audio buffer right after motion (before silent ESC pause)
    aud = cli.read_audio_recent(48000 * 4)
    time.sleep(0.3)
    _, rgb_after = cli.read_frame_rgb()
    Image.fromarray(rgb_after).save("/workspace/verify_after_move.png")

    # 3. Measure 3D mouse input-to-photon latency across 15 discrete yaw turns
    latencies_ms = []
    changed_count = 0
    for i in range(15):
        time.sleep(0.20)
        h0 = cli.read_frame_header()
        seq0 = h0["new_frame_seq"]
        hash0 = h0["pixel_hash"]
        t_send_ns = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
        dx = 45 if (i % 2 == 0) else -45
        cli.send({"op": "mouse_move_rel", "dx": dx, "dy": 0})
        t_wait0 = time.monotonic()
        while time.monotonic() - t_wait0 < 1.0:
            h1 = cli.read_frame_header()
            if h1["pixel_hash"] != hash0 and h1["new_frame_seq"] != seq0:
                dt_ms = (h1["host_mono_ns"] - t_send_ns) / 1e6
                if dt_ms > 0:
                    latencies_ms.append(dt_ms)
                changed_count += 1
                break
            time.sleep(0.002)

    # 4. Trigger ESC pause so vanilla MC flushes stats & advancements to disk cleanly
    cli.send({"op": "key", "code": "esc", "down": True})
    time.sleep(0.06)
    cli.send({"op": "key", "code": "esc", "down": False})
    time.sleep(1.5)
    _, rgb_esc = cli.read_frame_rgb()
    Image.fromarray(rgb_esc).save("/workspace/verify_paused.png")

    # Stereo audio buffer stats from active motion window
    audio_stats = {}
    if aud is not None:
        ah, pcm = aud
        l_ch = pcm[:, 0].astype(np.float64) / 32768.0 if len(pcm) else np.zeros(1)
        r_ch = pcm[:, 1].astype(np.float64) / 32768.0 if len(pcm) else np.zeros(1)
        diff = np.abs(l_ch - r_ch)
        audio_stats = {
            "sample_rate": ah["sample_rate"],
            "channels": ah["channels"],
            "total_frames": ah["total_frames"],
            "underruns": ah["underrun_count"],
            "peak_rms_l": round(float(max(audio_samples_l or [0.0])), 5),
            "peak_rms_r": round(float(max(audio_samples_r or [0.0])), 5),
            "stereo_lr_max_diff": round(float(diff.max()), 5),
            "stereo_lr_mean_diff": round(float(diff.mean()), 6),
        }

    dts_sorted = sorted(frame_dts_ms)
    if dts_sorted:
        p50_dt = round(dts_sorted[len(dts_sorted) // 2], 2)
        idx99 = min(len(dts_sorted) - 1, int(math.ceil(0.99 * (len(dts_sorted) - 1))))
        p99_dt = round(dts_sorted[idx99], 2)
        low1_fps = round(1000.0 / p99_dt, 2) if p99_dt > 0 else 0.0
    else:
        p50_dt = p99_dt = low1_fps = None

    steady_motion = {
        "duration_s": round(t_motion_dur, 2),
        "new_frames": new_frames_delta,
        "avg_new_fps": round(new_frames_delta / max(t_motion_dur, 1e-3), 2),
        "p50_frame_ms": p50_dt,
        "p99_frame_ms": p99_dt,
        "low1_fps": low1_fps,
    }

    lat_sorted = sorted(latencies_ms)
    p99_lat_idx = (
        min(len(lat_sorted) - 1, int(math.ceil(0.99 * (len(lat_sorted) - 1)))) if lat_sorted else 0
    )
    return {
        "hotkey_blocked": hotkey_blocked,
        "steady_motion": steady_motion,
        "mouse_probes_changed": f"{changed_count}/15",
        "input_to_photon_p50_ms": round(lat_sorted[len(lat_sorted) // 2], 2) if lat_sorted else None,
        "input_to_photon_p99_ms": round(lat_sorted[p99_lat_idx], 2) if lat_sorted else None,
        "audio": audio_stats,
    }


def main() -> None:
    report = {}
    report["isolation"] = check_isolation()
    report["offline_rust"] = check_offline_rust()
    report["llm_proxy"] = check_llm_proxy()

    cli = GetHereClient("/run/gethere/ipc")
    try:
        report["world_boot"] = wait_for_world_render(cli, timeout_s=90.0)
        if report["world_boot"].get("ready"):
            report["input_audio_perf"] = check_input_and_latency(cli)
    finally:
        cli.close()

    out = Path("/workspace/verify_report.json")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
