#!/usr/bin/env python3
"""
Host Preflight Benchmark & Concurrency Verifier for GetHere 1.0.
Launches N isolated dual-container runs pinned to disjoint CPU slices,
optionally spins up a local mock OpenAI SSE upstream to verify host llm_proxy_d
(route whitelist, API key isolation, TTFT/TPS telemetry & GetHere 2.0 delay injection),
executes scripts/run_pipeline_verify.py inside each untrusted agent container,
reconciles zero-mod judge_d stats, and emits a structured preflight_report.json.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import secrets
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "gethere"))
from orchestrator import DEFAULT_BASE, start_run, stop_run  # noqa: E402
from perf_d import grade_run  # noqa: E402

MOCK_SECRET = secrets.token_hex(24)


def start_mock_llm_upstream() -> tuple[ThreadingHTTPServer, int]:
    class MockHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length) if length > 0 else b""
            auth = self.headers.get("Authorization", "")
            auth_tag = "AUTH_OK" if auth == f"Bearer {MOCK_SECRET}" else "AUTH_FAIL"

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            tokens = [auth_tag, " ", "hello", " ", "from", " ", "gethere", " ", "proxy", "!"]
            for i, tok in enumerate(tokens):
                chunk_obj: dict[str, Any] = {
                    "id": "chatcmpl-mock",
                    "choices": [{"index": 0, "delta": {"content": tok}}],
                }
                if i == len(tokens) - 1:
                    chunk_obj["usage"] = {"prompt_tokens": 12, "completion_tokens": len(tokens)}
                line = f"data: {json.dumps(chunk_obj)}\n\n".encode("utf-8")
                self.wfile.write(f"{len(line):x}\r\n".encode("ascii") + line + b"\r\n")
                self.wfile.flush()
                time.sleep(0.005)
            done_line = b"data: [DONE]\n\n"
            self.wfile.write(f"{len(done_line):x}\r\n".encode("ascii") + done_line + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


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


def run_one_slot(
    slot_idx: int,
    base_dir: Path,
    mc_version: str,
    seed_dir: Path,
    world_cpus_override: str,
    agent_cpus_override: str,
    world_cores: int,
    agent_cores: int,
    core_offset: int,
    shared_world_cpus: str,
    shared_agent_cpus: str,
    server_mode: str,
    render_mode: str,
    render_distance: int,
    sim_distance: int,
    max_fps: int,
    lp_threads: int,
    world_mem: str,
    agent_mem: str,
    upstream_url: str,
    key_file: str,
    inject_ttft_ms: float,
    throttle_tps: float,
    runtime: bool = False,
) -> dict[str, Any]:
    if world_cpus_override and agent_cpus_override:
        w_cpus = world_cpus_override
        a_cpus = agent_cpus_override
    elif shared_world_cpus and shared_agent_cpus:
        w_cpus = shared_world_cpus
        a_cpus = shared_agent_cpus
    else:
        c0 = core_offset + slot_idx * (world_cores + agent_cores)
        w_cpus = f"{c0}-{c0 + world_cores - 1}"
        a_cpus = f"{c0 + world_cores}-{c0 + world_cores + agent_cores - 1}"
    run_id = f"preflight_c{slot_idx}_{secrets.token_hex(5)}"
    try:
        info = start_run(
            run_id=run_id,
            base_dir=base_dir,
            mc_version=mc_version,
            seed_dir=seed_dir,
            world_cpus=w_cpus,
            agent_cpus=a_cpus,
            world_mem=world_mem,
            agent_mem=agent_mem,
            budget_s=600,
            server_mode=server_mode,
            render_mode=render_mode,
            render_distance=render_distance,
            sim_distance=sim_distance,
            max_fps=max_fps,
            lp_threads=lp_threads,
            settle_s=2.0,
            upstream_url=upstream_url,
            key_file=key_file,
            inject_ttft_ms=inject_ttft_ms,
            throttle_tps=throttle_tps,
            world_image="gethere-world:runtime-v1" if runtime else "gethere-world:latest",
        )
    except BaseException:
        stop_run(run_id, base_dir)
        raise
    rec = None
    vstatus = {}
    try:
        if runtime:
            sys.path.insert(0, str(REPO_ROOT))
            from gethere.recording import Recorder

            rec = Recorder(
                Path(info["ipc_dir"]),
                Path(info["run_dir"]) / "recording",
                info["clock_start"]["start_mono_ns"],
            )
            rec.start()
        verify_src = REPO_ROOT / "scripts" / "run_pipeline_verify.py"
        ws_dir = Path(info["run_dir"]) / "agent_workspace"
        verify_dst = ws_dir / "run_pipeline_verify.py"
        verify_dst.write_text(verify_src.read_text(encoding="utf-8"), encoding="utf-8")

        cp = subprocess.run(
            [
                "docker",
                "exec",
                "-e",
                "GETHERE_SETTLE_S=30.0" if runtime else "GETHERE_SETTLE_S=1.0",
                info["agent_container"],
                "/opt/venv/bin/python3",
                "/workspace/run_pipeline_verify.py",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        time.sleep(2.5)
    finally:
        try:
            if rec:
                vstatus = rec.stop()
        finally:
            stop_run(run_id, base_dir)

    telem_dir = Path(info["telem_dir"])
    vrep = Path(info["run_dir"]) / "agent_workspace" / "verify_report.json"
    graded = grade_run(telem_dir, vrep, render_mode=render_mode, verify_rc=cp.returncode)
    graded["run_id"] = run_id
    graded["world_cpus"] = w_cpus
    graded["agent_cpus"] = a_cpus
    graded["verify_rc"] = cp.returncode
    if runtime:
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
    args.seed_dir = args.seed_dir or args.base_dir / "seeds/seed_42_easy"
    args.out = args.out or args.base_dir / "preflight_report.json"

    mock_srv = None
    upstream_url = ""
    key_file = ""
    tmp_key_path: Path | None = None
    if args.test_llm_proxy:
        mock_srv, port = start_mock_llm_upstream()
        upstream_url = f"http://127.0.0.1:{port}"
        tf = tempfile.NamedTemporaryFile("w", delete=False, prefix="gethere_mock_key_")
        tf.write(MOCK_SECRET)
        tf.close()
        tmp_key_path = Path(tf.name)
        key_file = str(tmp_key_path)

    host_metrics: dict[str, Any] = {}
    stop_mon = threading.Event()
    mon_t = threading.Thread(target=sample_host_metrics, args=(stop_mon, host_metrics), daemon=True)
    mon_t.start()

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

    t0 = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            futs = [
                ex.submit(
                    run_one_slot,
                    i,
                    Path(args.base_dir),
                    args.mc_version,
                    Path(args.seed_dir),
                    slot_pin_pairs[i][0] if slot_pin_pairs else "",
                    slot_pin_pairs[i][1] if slot_pin_pairs else "",
                    args.world_cores,
                    args.agent_cores,
                    args.core_offset,
                    args.shared_world_cpus,
                    args.shared_agent_cpus,
                    args.server_mode,
                    args.render_mode,
                    args.render_distance,
                    args.sim_distance,
                    args.max_fps,
                    args.lp_threads,
                    args.world_mem,
                    args.agent_mem,
                    upstream_url,
                    key_file,
                    args.inject_ttft_ms if args.test_llm_proxy else 0.0,
                    args.throttle_tps if args.test_llm_proxy else 0.0,
                    args.runtime,
                )
                for i in range(args.concurrency)
            ]
            results = [f.result() for f in futs]
    finally:
        stop_mon.set()
        mon_t.join(timeout=3.0)
        if mock_srv:
            mock_srv.shutdown()
        if tmp_key_path and tmp_key_path.exists():
            tmp_key_path.unlink()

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
