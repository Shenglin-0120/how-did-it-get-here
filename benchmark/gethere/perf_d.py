#!/usr/bin/env python3
"""
perf_d: GetHere Preflight & Runtime Performance Grader.
Aggregates black-box host telemetry from capture_perf.jsonl, audio_perf.jsonl,
judge_summary.json, server_overload.jsonl, and optional verify_report.json into
a strict health verdict (HEALTHY / DEGRADED / INVALID).

Strict grading invariants (zero false-HEALTHY fallbacks):
  - Never uses falsy `or` fallback when steady_motion FPS is 0.0 or missing.
  - Never cherry-picks top-5 seconds to mask prolonged 0 FPS stalls.
  - Enforces steady_motion FPS, P99 frame time ceiling, probe responsiveness,
    active coverage ratio, and verifier exit code (`verify_rc == 0`).
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(math.ceil(p * (len(s) - 1)))))
    return round(s[idx], 2)


def grade_run(
    telem_dir: Path,
    verify_report_path: Path | None = None,
    render_mode: str = "cpu",
    verify_rc: int | None = None,
) -> dict[str, Any]:
    cap_rows = _load_jsonl(telem_dir / "capture_perf.jsonl")
    aud_rows = _load_jsonl(telem_dir / "audio_perf.jsonl")
    over_rows = _load_jsonl(telem_dir / "server_overload.jsonl")
    llm_rows = _load_jsonl(telem_dir / "llm_telemetry.jsonl")

    judge_path = telem_dir / "judge_summary.json"
    judge = json.loads(judge_path.read_text(encoding="utf-8")) if judge_path.exists() else {}

    verify_expected = verify_report_path is not None
    verify: dict[str, Any] = {}
    if verify_report_path and verify_report_path.exists():
        verify = json.loads(verify_report_path.read_text(encoding="utf-8"))

    all_new_fps = [float(r.get("new_fps", 0.0)) for r in cap_rows]
    active_cap = [r for r in cap_rows if float(r.get("new_fps", 0.0)) >= 1.0]
    active_fps_vals = [float(r["new_fps"]) for r in active_cap]
    p99_ms_vals = [
        float(r["p99_frame_ms"]) for r in active_cap if float(r.get("p99_frame_ms", 0.0)) > 0
    ]
    low1_vals = [float(r["low1_fps"]) for r in active_cap if float(r.get("low1_fps", 0.0)) > 0]
    cap_avg_ms = [float(r["cap_avg_ms"]) for r in cap_rows]

    active_ratio = round(len(active_cap) / len(cap_rows), 4) if cap_rows else 0.0
    overall_avg_fps = round(sum(all_new_fps) / len(all_new_fps), 2) if all_new_fps else 0.0
    p50_active_fps = _percentile(active_fps_vals, 0.50)
    median_p99_ms = _percentile(p99_ms_vals, 0.50)

    # Extract explicit steady_motion fields without falsy `or` fallback!
    ia_perf = verify.get("input_audio_perf") or {}
    verify_motion = ia_perf.get("steady_motion")
    steady_fps: float | None = None
    steady_p50_ms: float | None = None
    steady_p99_ms: float | None = None
    steady_low1: float | None = None
    if isinstance(verify_motion, dict):
        if verify_motion.get("avg_new_fps") is not None:
            steady_fps = float(verify_motion["avg_new_fps"])
        if verify_motion.get("p50_frame_ms") is not None:
            steady_p50_ms = float(verify_motion["p50_frame_ms"])
        if verify_motion.get("p99_frame_ms") is not None:
            steady_p99_ms = float(verify_motion["p99_frame_ms"])
        if verify_motion.get("low1_fps") is not None:
            steady_low1 = float(verify_motion["low1_fps"])

    aud_hz = [float(r["eff_hz"]) for r in aud_rows if float(r.get("eff_hz", 0)) > 0]
    aud_underruns = max((int(r.get("underruns", 0)) for r in aud_rows), default=0)

    stats = judge.get("stats") or {}
    play_ticks = int(stats.get("play_time_ticks", 0))
    wall_ms = int(judge.get("wall_ms", 0))
    active_play_s = round(play_ticks / 20.0, 2)
    wall_s = round(wall_ms / 1000.0, 2) if wall_ms > 0 else 0.0
    pause_ratio = round(max(0.0, 1.0 - (active_play_s / wall_s)), 4) if wall_s > 0 else None

    video_summary = {
        "samples_total_s": len(cap_rows),
        "samples_active_s": len(active_cap),
        "active_sample_ratio": active_ratio,
        "overall_avg_new_fps": overall_avg_fps,
        "avg_new_fps_all_active": round(sum(active_fps_vals) / len(active_fps_vals), 2)
        if active_fps_vals
        else 0.0,
        "p50_active_fps": p50_active_fps,
        "steady_motion_fps": steady_fps,
        "steady_motion_p50_ms": steady_p50_ms,
        "steady_motion_p99_ms": steady_p99_ms,
        "steady_motion_1pct_low_fps": steady_low1,
        "worst_p99_frame_ms": round(max(p99_ms_vals), 2) if p99_ms_vals else None,
        "median_p99_frame_ms": median_p99_ms,
        "median_1pct_low_fps": _percentile(low1_vals, 0.50),
        "avg_xshm_copy_ms": round(sum(cap_avg_ms) / len(cap_avg_ms), 3) if cap_avg_ms else None,
    }

    audio_summary = {
        "samples_s": len(aud_rows),
        "avg_eff_hz": round(sum(aud_hz) / len(aud_hz), 1) if aud_hz else 0.0,
        "underruns": aud_underruns,
    }

    ttft_vals = [float(r["ttft_ms"]) for r in llm_rows if r.get("status") == 200]
    tps_vals = [float(r["decode_tps"]) for r in llm_rows if float(r.get("decode_tps", 0)) > 0]
    llm_summary = {
        "requests": len(llm_rows),
        "ttft_p50_ms": _percentile(ttft_vals, 0.50),
        "ttft_p99_ms": _percentile(ttft_vals, 0.99),
        "decode_tps_p50": _percentile(tps_vals, 0.50),
        "total_input_tokens": sum(int(r.get("input_tokens", 0)) for r in llm_rows),
        "total_output_tokens": sum(int(r.get("output_tokens", 0)) for r in llm_rows),
    }

    min_fps_threshold = 30.0 if render_mode == "gpu" else 5.5
    max_p99_ms_threshold = 120.0 if render_mode == "gpu" else 500.0
    min_active_ratio = 0.25

    reasons: list[str] = []
    status = "HEALTHY"

    def _degrade(reason: str) -> None:
        nonlocal status
        if status == "HEALTHY":
            status = "DEGRADED"
        reasons.append(reason)

    def _invalidate(reason: str) -> None:
        nonlocal status
        status = "INVALID"
        reasons.append(reason)

    # 1. Preflight verifier exit code & report presence
    if verify_rc is not None and verify_rc != 0:
        _invalidate(f"verify_rc:{verify_rc}")
    if verify_expected and not verify:
        _invalidate("missing_verify_report")

    # 2. Strict video rendering checks (NO top-5 cherry-picking, NO falsy `or` fallback!)
    if video_summary["samples_total_s"] == 0:
        _invalidate("no_video_samples")
    else:
        if verify_expected or verify:
            if steady_fps is None:
                _degrade("missing_steady_motion_fps")
            elif steady_fps < min_fps_threshold:
                _degrade(f"low_steady_fps:{steady_fps}<{min_fps_threshold}")
            if steady_p99_ms is None or steady_p99_ms <= 0.0:
                _degrade("missing_steady_p99_ms")
            elif steady_p99_ms > max_p99_ms_threshold:
                _degrade(f"high_steady_p99_ms:{steady_p99_ms}>{max_p99_ms_threshold}")
        else:
            # Runtime-only grading without preflight motion block: check sustained active coverage + median FPS + P99.
            # In singleplayer ESC-pause runs, Mojang save stats prove how much wall time was unpaused; scale coverage
            # floor by unpaused fraction so deliberate ESC thinking isn't misclassified as a frozen renderer, while
            # unpaused 55s-freeze regressions still strictly fail low_active_coverage.
            eff_min_active = min_active_ratio
            if pause_ratio is not None and play_ticks > 0 and pause_ratio > 0.0:
                unpaused_ratio = max(0.0, 1.0 - pause_ratio)
                eff_min_active = min(min_active_ratio, max(0.02, round(unpaused_ratio * 0.5, 4)))
            if active_ratio < eff_min_active:
                _degrade(f"low_active_coverage:{active_ratio}<{eff_min_active}")
            if p50_active_fps is None or p50_active_fps < min_fps_threshold:
                _degrade(f"low_p50_active_fps:{p50_active_fps}<{min_fps_threshold}")
            if median_p99_ms is None or median_p99_ms > max_p99_ms_threshold:
                _degrade(f"high_median_p99_ms:{median_p99_ms}>{max_p99_ms_threshold}")

    # 3. Audio checks
    if audio_summary["samples_s"] == 0 or abs(audio_summary["avg_eff_hz"] - 48000.0) > 2500.0:
        _degrade(f"audio_rate_drift:{audio_summary['avg_eff_hz']}")
    if aud_underruns > 0:
        _degrade(f"audio_underruns:{aud_underruns}")

    # 4. Server TPS & integrity checks
    if play_ticks <= 0:
        _degrade("zero_play_time_ticks")
    if len(over_rows) > 10:
        _degrade(f"server_overloads:{len(over_rows)}")
    if judge.get("integrity_ok") is False:
        _invalidate(f"integrity_violations:{len(judge.get('integrity_violations') or [])}")

    # 5. In-sandbox security, Rust, probe & proxy assertions
    if verify:
        iso = verify.get("isolation") or {}
        if not all(
            iso.get(k)
            for k in (
                "is_non_root",
                "rootfs_readonly",
                "network_isolated",
                "fb_shm_readonly",
                "audio_shm_readonly",
                "mc_hidden_from_proc",
            )
        ):
            _invalidate("isolation_check_failed")
        if not (verify.get("offline_rust") or {}).get("ok"):
            _degrade("offline_rust_failed")
        lp = verify.get("llm_proxy") or {}
        if lp.get("mounted") and not lp.get("ok"):
            _degrade("llm_proxy_failed")
        probes = str(ia_perf.get("mouse_probes_changed") or "0/0")
        if "/" in probes:
            a, b = probes.split("/", 1)
            if int(b) <= 0 or int(a) < int(b):
                _degrade(f"mouse_probes_incomplete:{probes}")
        if ia_perf.get("hotkey_blocked") is False:
            _invalidate("hotkey_whitelist_failed")

    return {
        "health_verdict": status,
        "render_mode": render_mode,
        "min_fps_threshold": min_fps_threshold,
        "max_p99_ms_threshold": max_p99_ms_threshold,
        "verify_rc": verify_rc,
        "reasons": reasons,
        "video": video_summary,
        "audio": audio_summary,
        "server": {
            "play_time_ticks": play_ticks,
            "active_play_s": active_play_s,
            "wall_s": wall_s,
            "pause_ratio": pause_ratio,
            "walk_one_cm": int(stats.get("walk_one_cm", 0)),
            "jump": int(stats.get("jump", 0)),
            "blocks_mined_total": int(stats.get("blocks_mined_total", 0)),
            "overload_warnings": len(over_rows),
            "integrity_ok": judge.get("integrity_ok", True),
            "integrity_violations": judge.get("integrity_violations") or [],
            "unlocked_advancements": judge.get("unlocked_count", 0),
            "verified_advancements": judge.get("verified_count", 0),
            "retracted_unverified": judge.get("retracted_unverified") or [],
            "partial_criteria": judge.get("partial_criteria") or {},
        },
        "llm_inference": llm_summary,
        "sandbox_verify": verify,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Grade GetHere run/preflight telemetry")
    ap.add_argument("--telem-dir", required=True)
    ap.add_argument("--verify-report", default="")
    ap.add_argument("--verify-rc", type=int, default=None)
    ap.add_argument("--render-mode", choices=["cpu", "gpu"], default="cpu")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rep = grade_run(
        Path(args.telem_dir),
        Path(args.verify_report) if args.verify_report else None,
        render_mode=args.render_mode,
        verify_rc=args.verify_rc,
    )
    Path(args.out).write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(rep, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
