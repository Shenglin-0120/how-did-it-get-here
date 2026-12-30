#!/usr/bin/env python3
"""
GetHere Dual-Container Docker Orchestrator with Unified Match Lifecycle Management.

Lifecycle (authoritative state stored in host-only telemetry/clock.shm):
  BOOTING -> READY -> RUNNING -> TIMEOUT -> SETTLING -> FINISHED

Guarantees:
  - The match wall-clock starts at 0 ms ONLY after the first playable Survival HUD
    frame is confirmed in fb.shm (MC boot time never drains the agent's budget).
  - capture_d, input_d, and judge_d all share the exact same monotonic & UTC clock
    origin from clock.shm.
  - input_d hard-blocks inputs before RUNNING and immediately releases all held keys
    + rejects further input the microsecond deadline_mono_ns is reached.
"""

from __future__ import annotations

import argparse
import json
import mmap
import os
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_BASE = Path("/var/lib/gethere")

if __package__:
    from .match_clock import MatchClock, STOP_MANUAL, STOP_TARGET_REACHED, STOP_TIMEOUT
else:
    from match_clock import MatchClock, STOP_MANUAL, STOP_TARGET_REACHED, STOP_TIMEOUT


def _run(cmd: list[str], check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def wait_for_files(paths: list[Path], timeout_s: float = 60.0) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        if all(p.exists() for p in paths):
            return
        time.sleep(0.2)
    missing = [str(p) for p in paths if not p.exists()]
    raise TimeoutError(f"Timed out waiting for IPC endpoints: {missing}")


def wait_for_first_playable_frame(
    fb_shm: Path, timeout_s: float = 90.0, resume_log: Path | None = None
) -> dict[str, Any]:
    """Pure-stdlib host detector waiting for live vanilla Survival HUD (1280x720 guiScale:3)."""
    t0 = time.monotonic()
    joined = None
    fd = os.open(str(fb_shm), os.O_RDONLY)
    mm = mmap.mmap(fd, 0, access=mmap.ACCESS_READ)
    try:
        while time.monotonic() - t0 < timeout_s:
            vals = struct.unpack_from("<8I8Q", mm, 0)
            magic, w, h, slot, new_seq = vals[0], vals[2], vals[3], vals[9], vals[10]
            if magic == 0x47484642 and w >= 640 and h >= 360 and new_seq >= 2:
                off = 128 + slot * w * h * 4
                frame = mm[off : off + w * h * 4]
                # 1. Exclude solid Mojang red splash screen via coarse upper-half sample
                r_sum = g_sum = b_sum = cnt = 0
                for y in range(40, h // 2, 60):
                    row_off = y * w * 4
                    for x in range(80, w - 80, 120):
                        i = row_off + x * 4
                        b_sum += frame[i]
                        g_sum += frame[i + 1]
                        r_sum += frame[i + 2]
                        cnt += 1
                is_mojang_red = (
                    cnt > 0 and (r_sum / cnt) > 180 and (g_sum / cnt) < 70 and (b_sum / cnt) < 70
                )

                # 2. Check bright red Survival HUD hearts above hotbar (scaled proportionally to resolution)
                hearts = 0
                if not is_mojang_red:
                    y0 = int(h * 570 / 720)
                    y1 = int(h * 650 / 720)
                    x0 = int(w * 350 / 1280)
                    x1 = int(w * 640 / 1280)
                    for y in range(y0, y1, 2):
                        row_off = y * w * 4
                        for x in range(x0, x1, 2):
                            i = row_off + x * 4
                            if frame[i + 2] > 180 and frame[i + 1] < 60 and frame[i] < 60:
                                hearts += 1
                # Restored players can have less than one heart, changed GUI scale,
                # or a death screen. Do not press respawn on their behalf.
                if resume_log and joined is None and resume_log.exists():
                    if "GetHereAgent joined the game" in resume_log.read_text(errors="replace"):
                        joined = time.monotonic()
                fallback = joined is not None and not is_mojang_red and time.monotonic() - joined >= 2
                if 40 <= hearts <= 2000 or fallback:
                    return {
                        "detector": "rejoin_fallback" if not 40 <= hearts <= 2000 else "hud",
                        "ready": True,
                        "boot_s": round(time.monotonic() - t0, 2),
                        "sampled_heart_px": hearts,
                        "new_frame_seq": new_seq,
                    }
            time.sleep(0.25)
    finally:
        mm.close()
        os.close(fd)
    return {"ready": False, "boot_s": round(time.monotonic() - t0, 2)}


def start_run(
    run_id: str,
    base_dir: Path,
    mc_version: str,
    seed_dir: Path,
    world_cpus: str = "0-2",
    agent_cpus: str = "3",
    world_mem: str = "5g",
    agent_mem: str = "4g",
    budget_s: int = 3600,
    allow_f3: bool = True,
    target_advancements: str = "",
    server_mode: str = "singleplayer",
    render_mode: str = "cpu",
    render_distance: int = 8,
    sim_distance: int = 6,
    max_fps: int = 0,
    lp_threads: int = 0,
    wait_ready: bool = True,
    settle_s: float = 0.0,
    upstream_url: str = "",
    key_file: str = "",
    ca_cert: str = "",
    inject_ttft_ms: float = 0.0,
    throttle_tps: float = 0.0,
    world_image: str = "gethere-world:latest",
    agent_image: str = "gethere-agent:latest",
    resume_dir: Path | None = None,
    on_ready=None,
) -> dict[str, Any]:
    base_dir = base_dir.resolve()
    mc_cache = base_dir / "mc_cache"
    run_dir = base_dir / "runs" / run_id
    run_state = run_dir / "world_state"
    ipc_dir = run_dir / "ipc"
    agent_ws = run_dir / "agent_workspace"
    telem_dir = run_state / "telemetry"

    for d in (run_state, ipc_dir, agent_ws, telem_dir):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(ipc_dir, 0o755)
    try:
        os.chown(agent_ws, 10001, 10001)
    except PermissionError:
        os.chmod(agent_ws, 0o777)

    world_name = f"gethere-world-{run_id}"
    agent_name = f"gethere-agent-{run_id}"
    for cname in (agent_name, world_name):
        _run(["docker", "rm", "-f", cname], check=False, capture=True)

    # 0. Initialize host-owned unified MatchClock in BOOTING phase (inputs hard-blocked, elapsed=0)
    clock_path = telem_dir / "clock.shm"
    if clock_path.exists():
        clock_path.unlink()
    clk = MatchClock(clock_path, writable=True, budget_ms=budget_s * 1000)

    # 1. Start trusted host llm_proxy_d (optional when upstream_url provided)
    proxy_proc = None
    llm_sock = ipc_dir / "llm.sock"
    if upstream_url:
        proxy_cmd = [
            sys.executable,
            "-u",
            str(Path(__file__).resolve().parent / "llm_proxy_d.py"),
            "--unix-sock",
            str(llm_sock),
            "--upstream",
            upstream_url,
            "--telemetry-log",
            str(telem_dir / "llm_telemetry.jsonl"),
            "--inject-ttft-ms",
            str(inject_ttft_ms),
            "--throttle-tps",
            str(throttle_tps),
        ]
        if key_file:
            proxy_cmd.extend(["--key-file", key_file])
        if ca_cert:
            proxy_cmd.extend(["--ca-cert", ca_cert])
        proxy_log = (telem_dir / "llm_proxy.log").open("w", encoding="utf-8")
        proxy_proc = subprocess.Popen(proxy_cmd, stdout=proxy_log, stderr=subprocess.STDOUT)
        wait_for_files([llm_sock], timeout_s=15.0)

    # 2. Launch trusted gethere-world container (reads clock.shm from /run_state/telemetry/clock.shm)
    eff_max_fps = max_fps if max_fps > 0 else (80 if render_mode == "gpu" else 120)
    world_cmd = [
        "docker",
        "run",
        "-d",
        "--name",
        world_name,
        "--hostname",
        "localhost",
        "--network=none",
        "--cpuset-cpus",
        world_cpus,
        "--memory",
        world_mem,
        "--shm-size=1g",
        "-e",
        f"MC_META=/mc_cache/versions/{mc_version}/launch_meta.json",
        "-e",
        "WORLD_NAME=gethere_run",
        "-e",
        "SEED_TEMPLATE=/seed_template",
        "-e",
        f"BUDGET_MS={budget_s * 1000}",
        "-e",
        f"ALLOW_F3={'1' if allow_f3 else '0'}",
        "-e",
        f"TARGET_ADVANCEMENTS={target_advancements}",
        "-e",
        f"SERVER_MODE={server_mode}",
        "-e",
        f"RENDER_MODE={render_mode}",
        "-e",
        f"MC_RENDER_DISTANCE={render_distance}",
        "-e",
        f"MC_SIM_DISTANCE={sim_distance}",
        "-e",
        f"MC_MAX_FPS={eff_max_fps}",
    ]
    if render_mode == "gpu":
        world_cmd.extend(["--gpus", "all", "-e", "NVIDIA_DRIVER_CAPABILITIES=all"])
    if lp_threads > 0:
        world_cmd.extend(["-e", f"LP_NUM_THREADS={lp_threads}"])
    if resume_dir:
        if server_mode != "dedicated" or not (resume_dir / "baseline.json").is_file():
            raise ValueError("Restoring a checkpoint requires a dedicated world and a baseline")
        world_cmd.extend(["-v", f"{resume_dir.resolve()}:/resume:ro"])
    world_cmd.extend(
        [
            "-v",
            f"{mc_cache}:/mc_cache:ro",
            "-v",
            f"{seed_dir.resolve()}:/seed_template:ro",
            "-v",
            f"{run_state}:/run_state:rw",
            "-v",
            f"{ipc_dir}:/run/gethere/ipc:rw",
            world_image,
        ]
    )
    _run(world_cmd)

    fb_shm = ipc_dir / "fb.shm"
    audio_shm = ipc_dir / "audio.shm"
    input_sock = ipc_dir / "input.sock"
    judge_sock = telem_dir / "judge.sock"
    wait_for_files([fb_shm, audio_shm, input_sock, judge_sock], timeout_s=60.0)
    os.chmod(fb_shm, 0o444)
    os.chmod(audio_shm, 0o444)

    # 2.5 Pre-launch untrusted gethere-agent container while clock is still BOOTING
    # (input_d hard-blocks all non-ping commands until phase == RUNNING, eliminating container-start lag after HUD!)
    agent_cmd = [
        "docker",
        "run",
        "-d",
        "--name",
        agent_name,
        "--hostname",
        "localhost",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges:true",
        "--pids-limit=256",
        "--cpuset-cpus",
        agent_cpus,
        "--memory",
        agent_mem,
        "--memory-swap",
        agent_mem,
        "--ulimit",
        "nofile=1024:1024",
        "--ulimit",
        "fsize=536870912:536870912",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=512m",
        "-u",
        "10001:10001",
        "-e",
        "GETHERE_IPC_DIR=/run/gethere/ipc",
        "-v",
        f"{fb_shm}:/run/gethere/ipc/fb.shm:ro",
        "-v",
        f"{audio_shm}:/run/gethere/ipc/audio.shm:ro",
        "-v",
        f"{input_sock}:/run/gethere/ipc/input.sock:rw",
        "-v",
        f"{agent_ws}:/workspace:rw",
    ]
    if llm_sock.exists():
        agent_cmd.extend(["-v", f"{llm_sock}:/run/gethere/ipc/llm.sock:rw"])
    agent_cmd.append(agent_image)
    _run(agent_cmd)

    # 3. Lifecycle BOOTING -> READY -> RUNNING: wait for first playable Survival HUD frame!
    ready_info: dict[str, Any] = {"ready": True, "boot_s": 0.0}
    if on_ready:
        on_ready()
    if wait_ready:
        ready_info = wait_for_first_playable_frame(
            fb_shm, timeout_s=90.0, resume_log=telem_dir / "server_stdout.log" if resume_dir else None
        )
        if not ready_info.get("ready"):
            clk.freeze_timeout(STOP_MANUAL, "world_boot_timeout")
            clk.close()
            stop_run(run_id, base_dir, stop_reason=STOP_MANUAL)
            raise TimeoutError(
                f"Vanilla MC did not reach playable Survival HUD within 90s: {ready_info}"
            )
        clk.set_ready(f"hud_confirmed_at_{ready_info['boot_s']}s")
        if settle_s > 0:
            time.sleep(settle_s)
    else:
        clk.set_ready("wait_ready_skipped")

    # Start official match clock ONLY now that both world HUD and agent sandbox are ready!
    clk_state = clk.start_running("agent_released")
    clk.close()

    info = {
        "run_id": run_id,
        "world_container": world_name,
        "agent_container": agent_name,
        "run_dir": str(run_dir),
        "ipc_dir": str(ipc_dir),
        "telem_dir": str(telem_dir),
        "clock_shm": str(clock_path),
        "world_cpus": world_cpus,
        "agent_cpus": agent_cpus,
        "server_mode": server_mode,
        "budget_s": budget_s,
        "boot_ready": ready_info,
        "clock_start": {
            "start_mono_ns": clk_state["start_mono_ns"],
            "start_utc_ns": clk_state["start_utc_ns"],
            "deadline_mono_ns": clk_state["deadline_mono_ns"],
            "deadline_utc_ns": clk_state["deadline_utc_ns"],
        },
        "llm_proxy_pid": proxy_proc.pid if proxy_proc else None,
    }
    (run_dir / "run_meta.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"[orchestrator] STARTED dual-container run (phase=RUNNING): {json.dumps(info)}", flush=True)
    return info


def stop_run(run_id: str, base_dir: Path, stop_reason: int = STOP_MANUAL) -> None:
    """Enforce TIMEOUT -> SETTLING -> FINISHED lifecycle with clean save flush & final judge reconciliation."""
    run_dir = base_dir.resolve() / "runs" / run_id
    clock_path = run_dir / "world_state" / "telemetry" / "clock.shm"
    clk: MatchClock | None = None
    if clock_path.exists():
        clk = MatchClock(clock_path, writable=True)
        # 1. TIMEOUT: input_d immediately releases all keys & rejects any further agent input
        clk.freeze_timeout(stop_reason, "orchestrator_stop")
        # 2. SETTLING: kill agent, then cleanly flush MC & dedicated server saves before final judge reconciliation
        clk.set_settling("stopping_agent_and_flushing_world")

    meta_p = run_dir / "run_meta.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        pid = meta.get("llm_proxy_pid")
        if pid:
            try:
                os.kill(int(pid), 15)
            except ProcessLookupError:
                pass

    _run(["docker", "rm", "-f", f"gethere-agent-{run_id}"], check=False, capture=True)
    # SIGTERM to world container triggers graceful client + dedicated server save-all/stop + judge_d final reconcile
    _run(["docker", "stop", "-t", "20", f"gethere-world-{run_id}"], check=False, capture=True)
    _run(["docker", "rm", "-f", f"gethere-world-{run_id}"], check=False, capture=True)

    if clk is not None:
        clk.set_finished("final_reconcile_complete")
        clk.close()
    print(f"[orchestrator] STOPPED run (phase=FINISHED): {run_id}", flush=True)


def wait_for_match_end(run_id: str, base_dir: Path, poll_s: float = 0.25) -> int:
    """Host supervisor loop: waits until deadline expires or provisional target_reached, then stops cleanly."""
    run_dir = base_dir.resolve() / "runs" / run_id
    telem_dir = run_dir / "world_state" / "telemetry"
    clock_path = telem_dir / "clock.shm"
    sentinel_path = telem_dir / "target_reached.json"
    clk = MatchClock(clock_path, writable=False)
    try:
        while True:
            st = clk.read()
            if st["phase"] >= 3:  # TIMEOUT or beyond
                return STOP_TIMEOUT
            if sentinel_path.exists():
                return STOP_TARGET_REACHED
            time.sleep(poll_s)
    finally:
        clk.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="GetHere Dual-Container Orchestrator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("start")
    ps.add_argument("--run-id", required=True)
    ps.add_argument("--base-dir", default=DEFAULT_BASE)
    ps.add_argument("--mc-version", default="26.4.1")
    ps.add_argument("--seed-dir", required=True)
    ps.add_argument("--world-cpus", default="0-2")
    ps.add_argument("--agent-cpus", default="3")
    ps.add_argument("--world-mem", default="5g")
    ps.add_argument("--agent-mem", default="4g")
    ps.add_argument("--budget-s", type=int, default=3600)
    ps.add_argument("--no-f3", action="store_true")
    ps.add_argument("--target-advancements", default="")
    ps.add_argument("--server-mode", choices=["singleplayer", "dedicated"], default="singleplayer")
    ps.add_argument("--render-mode", choices=["cpu", "gpu"], default="cpu")
    ps.add_argument("--render-distance", type=int, default=8)
    ps.add_argument("--sim-distance", type=int, default=6)
    ps.add_argument("--max-fps", type=int, default=0)
    ps.add_argument("--lp-threads", type=int, default=0)
    ps.add_argument("--no-wait-ready", action="store_true")
    ps.add_argument("--settle-s", type=float, default=0.0)
    ps.add_argument("--upstream-url", default="")
    ps.add_argument("--key-file", default="")
    ps.add_argument("--ca-cert", default="")
    ps.add_argument("--inject-ttft-ms", type=float, default=0.0)
    ps.add_argument("--throttle-tps", type=float, default=0.0)

    pe = sub.add_parser("stop")
    pe.add_argument("--run-id", required=True)
    pe.add_argument("--base-dir", default=DEFAULT_BASE)

    args = ap.parse_args()
    if args.cmd == "start":
        start_run(
            run_id=args.run_id,
            base_dir=Path(args.base_dir),
            mc_version=args.mc_version,
            seed_dir=Path(args.seed_dir),
            world_cpus=args.world_cpus,
            agent_cpus=args.agent_cpus,
            world_mem=args.world_mem,
            agent_mem=args.agent_mem,
            budget_s=args.budget_s,
            allow_f3=not args.no_f3,
            target_advancements=args.target_advancements,
            server_mode=args.server_mode,
            render_mode=args.render_mode,
            render_distance=args.render_distance,
            sim_distance=args.sim_distance,
            max_fps=args.max_fps,
            lp_threads=args.lp_threads,
            wait_ready=not args.no_wait_ready,
            settle_s=args.settle_s,
            upstream_url=args.upstream_url,
            key_file=args.key_file,
            ca_cert=args.ca_cert,
            inject_ttft_ms=args.inject_ttft_ms,
            throttle_tps=args.throttle_tps,
        )
    else:
        stop_run(args.run_id, Path(args.base_dir))


if __name__ == "__main__":
    main()
