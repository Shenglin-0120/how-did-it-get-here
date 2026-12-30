#!/usr/bin/env python3
"""Verify concurrent game, input, capture and recording health on the host."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from gethere.orchestrator import DEFAULT_BASE, start_run, stop_run  # noqa: E402
from gethere.perf_d import grade_run  # noqa: E402
from gethere.recording import Recorder, probe_codec  # noqa: E402


def sample_host_metrics(stop_ev: threading.Event, out: dict[str, Any]) -> None:
    """Background host GPU VRAM/util and CPU load sampler during concurrency test."""
    vram_samples: list[int] = []
    gpu_util_samples: list[int] = []
    load_samples: list[float] = []
    while not stop_ev.is_set():
        try:
            cp = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=memory.used,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if cp.returncode == 0 and cp.stdout.strip():
                parts = [p.strip() for p in cp.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 2:
                    vram_samples.append(int(parts[0]))
                    gpu_util_samples.append(int(parts[1]))
        except Exception:
            pass
        try:
            load_samples.append(round(os.getloadavg()[0], 2))
        except Exception:
            pass
        stop_ev.wait(1.0)
    out["gpu_vram_min_mib"] = min(vram_samples) if vram_samples else None
    out["gpu_vram_peak_mib"] = max(vram_samples) if vram_samples else None
    out["gpu_vram_delta_mib"] = (max(vram_samples) - min(vram_samples)) if vram_samples else None
    out["gpu_util_peak_pct"] = max(gpu_util_samples) if gpu_util_samples else None
    out["host_load1_peak"] = max(load_samples) if load_samples else None


def run_one_slot(slot_idx: int, args: argparse.Namespace, pin: tuple[str, str] | None) -> dict:
    if pin:
        w_cpus, a_cpus = pin
    elif args.shared_world_cpus and args.shared_agent_cpus:
        w_cpus, a_cpus = args.shared_world_cpus, args.shared_agent_cpus
    else:
        start = args.core_offset + slot_idx * (args.world_cores + args.agent_cores)
        split = start + args.world_cores
        w_cpus = f"{start}-{split - 1}"
        a_cpus = f"{split}-{split + args.agent_cores - 1}"
    run_id = f"preflight_c{slot_idx}_{secrets.token_hex(5)}"
    with ExitStack() as cleanup:
        proxy = None
        if args.test_llm_proxy:
            from research.mock_proxy import mock_proxy

            run_dir = args.base_dir.resolve() / "runs" / run_id
            proxy = cleanup.enter_context(mock_proxy(run_dir, args.inject_ttft_ms, args.throttle_tps))
        cleanup.callback(stop_run, run_id, args.base_dir)
        info = start_run(
            run_id=run_id,
            base_dir=args.base_dir,
            mc_version=args.mc_version,
            seed_dir=args.seed_dir,
            world_cpus=w_cpus,
            agent_cpus=a_cpus,
            world_mem=args.world_mem,
            agent_mem=args.agent_mem,
            budget_s=600,
            server_mode=args.server_mode,
            render_mode=args.render_mode,
            render_distance=args.render_distance,
            sim_distance=args.sim_distance,
            max_fps=args.max_fps,
            lp_threads=args.lp_threads,
            settle_s=2.0,
            proxy_socket=proxy,
            world_image="gethere-world:runtime-v1" if args.runtime else "gethere-world:latest",
        )
        vstatus = {}
        if args.runtime:
            rec = Recorder(
                Path(info["ipc_dir"]),
                Path(info["run_dir"]) / "recording",
                info["clock_start"]["start_mono_ns"],
                codec=args.codec,
            )
            rec.start()
            cleanup.callback(lambda: vstatus.update(rec.stop()))
        verify_src = REPO_ROOT / "scripts" / "run_pipeline_verify.py"
        ws_dir = Path(info["run_dir"]) / "agent_workspace"
        verify_dst = ws_dir / "run_pipeline_verify.py"
        verify_dst.write_text(verify_src.read_text(encoding="utf-8"), encoding="utf-8")

        cp = subprocess.run(
            [
                "docker",
                "exec",
                "-e",
                "GETHERE_SETTLE_S=30.0" if args.runtime else "GETHERE_SETTLE_S=1.0",
                info["agent_container"],
                "/opt/venv/bin/python3",
                "/workspace/run_pipeline_verify.py",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        time.sleep(2.5)

    telem_dir = Path(info["telem_dir"])
    vrep = Path(info["run_dir"]) / "agent_workspace" / "verify_report.json"
    graded = grade_run(telem_dir, vrep, render_mode=args.render_mode, verify_rc=cp.returncode)
    graded["run_id"] = run_id
    graded["world_cpus"] = w_cpus
    graded["agent_cpus"] = a_cpus
    graded["verify_rc"] = cp.returncode
    if args.runtime:
        graded["recording"] = vstatus
        if not vstatus.get("ok") or not vstatus.get("frames") or not vstatus.get("segments"):
            graded["health_verdict"] = "INVALID"
            graded["reasons"].append("missing_or_invalid_recording")
    if cp.returncode != 0:
        graded["verify_stderr"] = cp.stderr[-600:]
    return graded


def main() -> None:
    ap = argparse.ArgumentParser(description="Run GetHere host preflight concurrency check")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument(
        "--runtime", action="store_true", help="Preflight with runtime image and full recording"
    )
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE)
    ap.add_argument("--mc-version", default="26.4.1")
    ap.add_argument("--seed-dir", type=Path)
    ap.add_argument("--world-cores", type=int, default=6)
    ap.add_argument("--agent-cores", type=int, default=2)
    ap.add_argument("--core-offset", type=int, default=0)
    ap.add_argument("--shared-world-cpus", default="")
    ap.add_argument("--shared-agent-cpus", default="")
    ap.add_argument(
        "--slot-cpus",
        default="",
        help="Optional semicolon-separated per-slot CPU pins: 'w0|a0;w1|a1;...' (for hybrid P+E core topologies)",
    )
    ap.add_argument("--server-mode", choices=["singleplayer", "dedicated"], default="singleplayer")
    ap.add_argument("--render-mode", choices=["cpu", "gpu"], default="cpu")
    ap.add_argument("--render-distance", type=int, default=8)
    ap.add_argument("--sim-distance", type=int, default=6)
    ap.add_argument("--max-fps", type=int, default=0)
    ap.add_argument("--lp-threads", type=int, default=0)
    ap.add_argument("--world-mem", default="5g")
    ap.add_argument("--agent-mem", default="4g")
    ap.add_argument("--test-llm-proxy", action="store_true")
    ap.add_argument("--inject-ttft-ms", type=float, default=200.0)
    ap.add_argument("--throttle-tps", type=float, default=25.0)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.runtime:
        args.codec = probe_codec()
    args.seed_dir = args.seed_dir or args.base_dir / "seeds/seed_42_easy"
    args.out = args.out or args.base_dir / "preflight_report.json"

    slot_pin_pairs: list[tuple[str, str]] = []
    if args.slot_cpus:
        for item in args.slot_cpus.split(";"):
            item = item.strip()
            if not item:
                continue
            w_p, a_p = item.split("|", 1)
            slot_pin_pairs.append((w_p.strip(), a_p.strip()))
        if len(slot_pin_pairs) < args.concurrency:
            raise SystemExit(
                f"--slot-cpus provided {len(slot_pin_pairs)} pairs, need {args.concurrency}"
            )

    host_metrics: dict[str, Any] = {}
    stop_mon = threading.Event()
    mon_t = threading.Thread(target=sample_host_metrics, args=(stop_mon, host_metrics), daemon=True)
    mon_t.start()

    t0 = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            futs = [
                ex.submit(run_one_slot, i, args, slot_pin_pairs[i] if slot_pin_pairs else None)
                for i in range(args.concurrency)
            ]
            results = [f.result() for f in futs]
    finally:
        stop_mon.set()
        mon_t.join(timeout=3.0)

    pinned = bool(slot_pin_pairs or (args.shared_world_cpus and args.shared_agent_cpus))
    out = {
        "concurrency": args.concurrency,
        "mc_version": args.mc_version,
        "server_mode": args.server_mode,
        "render_mode": args.render_mode,
        # Explicit pins can vary per slot. Use the recorded cpusets in that case.
        "world_cores_per_slot": None if pinned else args.world_cores,
        "agent_cores_per_slot": None if pinned else args.agent_cores,
        "render_distance": args.render_distance,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "all_healthy": all(r.get("health_verdict") == "HEALTHY" for r in results),
        "host_metrics": host_metrics,
        "slots": results,
    }
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
