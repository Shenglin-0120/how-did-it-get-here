"""Passive measurement only. The active motion test is restricted to disposable DEV42 runs."""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from .match_clock import mono_ns


def gpu():
    try:
        row = subprocess.check_output(
            [
                "nvidia-smi",
                "--id=0",
                "--query-gpu=utilization.gpu,memory.used,utilization.encoder,encoder.stats.sessionCount",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
        )
        return dict(
            zip(
                ("gpu_pct", "vram_mib", "encoder_pct", "encoder_sessions"),
                (int(v) for v in row.split(",")),
                strict=True,
            )
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def tail(path):
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, os.fstat(fh.fileno()).st_size - 4096))
            lines = fh.read().split(b"\n")
            return json.loads(lines[-2]) if len(lines) >= 2 else {}
    except (ValueError, OSError):
        return {}


def cpu_times():
    times = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(times), times[3] + times[4]


def passive_issue(now, cap, audio, free, policy):
    if free < policy["reserve_bytes"]:
        return "disk_reserve"
    for name, rec in (("capture", cap), ("audio", audio)):
        if not rec.get("ts_ns") or now - rec["ts_ns"] > policy["max_stale_s"] * 10**9:
            return name + "_stalled"
    if cap["cap_fps"] < policy["min_capture_hz"]:
        return "low_capture_hz"
    if cap.get("capture_p99_ms", 0) > policy["max_capture_p99_ms"]:
        return "slow_capture"
    return None


DEFAULTS = dict(
    min_capture_hz=30,
    max_capture_p99_ms=120,
    max_stale_s=5,
    consecutive_bad_seconds=5,
    reserve_bytes=4 * 1024**3,
)


class Monitor:
    def __init__(self, folder, journal, recorder, containers, policy=None):
        self.tel = Path(folder) / "world_state" / "telemetry"
        self.j = journal
        self.recorder = recorder
        self.containers = containers
        self.policy = DEFAULTS | (policy or {})
        self.done = threading.Event()
        self.th = threading.Thread(target=self._monitor, daemon=True)
        self.invalid = None
        self.samples = 0
        self.bad = 0
        self.issues = {}
        self.last = None
        self.recording_issues = {}
        self.frames = None
        self.progress_ns = None

    def start(self):
        self.th.start()

    def _monitor(self):
        try:
            self._loop()
        except Exception as e:
            self.invalid = "health_monitor_" + type(e).__name__

    def _loop(self):
        last = cpu_times()
        while not self.done.is_set():
            now = mono_ns()
            cap = tail(self.tel / "capture_perf.jsonl")
            audio = tail(self.tel / "audio_perf.jsonl")
            free = shutil.disk_usage(self.tel).free
            err = passive_issue(now, cap, audio, free, self.policy)
            if self.containers and self.samples % 5 == 0:
                try:
                    state = subprocess.check_output(
                        ["docker", "inspect", "--format", "{{.State.Running}}", *self.containers],
                        text=True,
                        timeout=3,
                    )
                    if state.split() != ["true"] * len(self.containers):
                        if not self.done.is_set():
                            self.invalid = "container_exited"
                except subprocess.SubprocessError:
                    if not self.done.is_set():
                        self.invalid = "docker_inspect_failed"
            cur = cpu_times()
            cpu = round(100 * (1 - (cur[1] - last[1]) / max(1, cur[0] - last[0])), 2)
            last = cur
            available = (
                int(
                    next(
                        l.split()[1]
                        for l in Path("/proc/meminfo").read_text().splitlines()
                        if l.startswith("MemAvailable:")
                    )
                )
                * 1024
            )
            rec = self.recorder.status()
            host_gpu = gpu()
            if self.done.is_set():
                return
            recording_issue = None
            if self.frames != rec["frames"]:
                self.frames = rec["frames"]
                self.progress_ns = now
            if not rec["ok"] or not rec["running"]:
                recording_issue = "encoder_stopped"
            elif now - self.progress_ns >= self.policy["max_stale_s"] * 10**9:
                recording_issue = "encoder_stalled"
            elif rec.get("queue_overflows"):
                recording_issue = "queue_overflow"
            if recording_issue:
                self.recording_issues.setdefault(recording_issue, now)
            self.samples += 1
            self.last = now
            if err:
                self.issues[err] = self.issues.get(err, 0) + 1
            self.bad = self.bad + 1 if err else 0
            if err == "disk_reserve" or self.bad >= self.policy["consecutive_bad_seconds"]:
                self.invalid = err
            self.j.emit(
                "health",
                ns=now,
                cpu_pct=cpu,
                mem_available=available,
                free_bytes=free,
                gpu=host_gpu,
                capture_hz=cap.get("cap_fps"),
                changed_hz=cap.get("new_fps"),
                capture_ms=[cap.get("capture_p" + q + "_ms") for q in ("50", "95", "99")],
                changed_ms=[cap.get("p" + q + "_frame_ms") for q in ("50", "95", "99")],
                render_fps=None,
                audio_hz=audio.get("eff_hz"),
                underruns=audio.get("underruns"),
                last_overload=tail(self.tel / "server_overload.jsonl") or None,
                recording={
                    k: rec.get(k)
                    for k in (
                        "frames",
                        "queue_depth",
                        "queue_overflows",
                        "dropped_frames",
                        "source_seq_gaps",
                        "audio_missing_samples",
                        "ok",
                    )
                },
                issue=err,
                recording_issue=recording_issue,
            )
            self.done.wait(max(0.01, 1 - (mono_ns() - now) / 1e9))

    def stop(self):
        self.done.set()
        if self.th.ident:
            self.th.join()
        return {
            "samples": self.samples,
            "issues": self.issues,
            "invalid": self.invalid,
            "policy": self.policy,
            "render_fps_available": False,
            "recording_issues": self.recording_issues,
        }
