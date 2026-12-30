"""Single-slot Linux Native acceptance on disposable DEV42, with recording enabled."""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import signal
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

from ..evidence import atomic
from ..health import gpu
from ..match_clock import STOP_MANUAL
from ..perf_d import grade_run
from ..recording import Recorder, probe_codec
from ..seed_manager import VERSION
from ..world_data import _nbt
from .native import NativeBackend, local_template, make_run_dir

VERIFY = Path(__file__).resolve().parents[2] / "scripts/run_pipeline_verify.py"


def _renderer(tel):
    """Read Minecraft's final selection, ignoring rejected devices and extension lists."""
    backend = driver = device = None
    with contextlib.suppress(FileNotFoundError):
        with (tel / "mc_stdout.log").open(errors="replace") as log:
            for line in log:
                msg = line.rsplit("[Render thread/INFO]: ", 1)[-1].strip()
                if msg.startswith("Using graphics backend "):
                    selection = msg.removeprefix("Using graphics backend ")
                    backend, _, driver = selection.partition(", using drivers: ")
                    device = None
                elif msg.startswith("Using graphics device: "):
                    device = msg.removeprefix("Using graphics device: ")
    markers = (
        "llvmpipe", "lavapipe", "softpipe", "swiftshader", "swrast",
        "software rasterizer", "software renderer",
    )
    software = any(s in device.lower() for s in markers) if device else None
    return dict(backend=backend, driver=driver or None, device=device, software=software)


def _verify(backend, log, cancel):
    """Run the same motion and compiler checks as Docker inside the pinned sandbox."""
    command = backend.sandbox.command + [
        "/usr/bin/env",
        "GETHERE_SETTLE_S=30.0",
        "/opt/venv/bin/python3",
        "-IB",
        f"/workspace/{VERIFY.name}",
    ]
    samples, loads = [], []
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as proc:
        # Native builds the offline Cargo template from source on one CPU.
        stop_at = time.monotonic() + 480
        next_sample = 0
        try:
            while proc.poll() is None:
                if cancel.wait(0.1):
                    raise InterruptedError("DEV42 preflight cancelled")
                if backend.world.proc.poll() is not None:
                    raise RuntimeError("World stopped during DEV42 preflight")
                now = time.monotonic()
                if now >= stop_at:
                    raise TimeoutError("DEV42 verification timed out")
                if now >= next_sample:
                    next_sample = now + 1
                    loads.append(round(os.getloadavg()[0], 2))
                    if sample := gpu():
                        samples.append(sample)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
    vram = [s["vram_mib"] for s in samples]
    metrics = {
        "gpu_vram_min_mib": min(vram, default=None),
        "gpu_vram_peak_mib": max(vram, default=None),
        "gpu_vram_delta_mib": max(vram) - min(vram) if vram else None,
        "gpu_util_peak_pct": max((s["gpu_pct"] for s in samples), default=None),
        "host_load1_peak": max(loads, default=None),
    }
    return proc.returncode, metrics


def preflight(base, pair, cancel) -> Path:
    """Caller holds the native instance lease. Never load a measured seed or adapter."""
    if cancel.is_set():
        raise InterruptedError("DEV42 preflight cancelled")
    started = time.monotonic()
    codec = probe_codec()
    base = Path(base).resolve()
    run_id = "preflight_" + secrets.token_hex(6)
    root = base / "runs" / run_id
    out = base / f"{run_id}.json"
    trial = SimpleNamespace(
        base=base,
        id=run_id,
        root=root,
        tel=root / "world_state/telemetry",
        cpu_pair=pair,
        budget=600,
        seed=local_template(base),
        resume=None,
        target="",
        cancel=cancel,
    )
    make_run_dir(root)
    backend = NativeBackend(trial)

    def ready():
        # Older DEV42 templates predate the freeze marker. Verify the actual
        # loaded seed before allowing any scripted input.
        world = root / "world_state/dedicated_server/world"
        if _nbt(world / "data/minecraft/world_gen_settings.dat")["data"]["seed"] != 42:
            raise ValueError("Motion preflight requires DEV42")
        script = backend.sandbox.workspace / VERIFY.name
        shutil.copyfile(VERIFY, script)
        script.chmod(0o444)  # Host umask is 077, verifier runs as the agent UID.

    with contextlib.ExitStack() as cleanup, out.with_suffix(".log").open("xb") as log:
        cleanup.callback(backend.close)
        cleanup.callback(backend.world.close, STOP_MANUAL)
        meta = backend.start(on_ready=ready)
        recorder = Recorder(
            root / "ipc", root / "recording", meta["clock_start"]["start_mono_ns"], codec=codec
        )
        recorder.start()
        try:
            rc, metrics = _verify(backend, log, cancel)
            if cancel.wait(2.5):
                raise InterruptedError("DEV42 preflight cancelled")
        finally:
            recording = recorder.stop()

    # Sandbox.close returns the workspace to the host before grading. The
    # server and judge must already have flushed the authoritative tick count.
    report = root / "agent_workspace/verify_report.json"
    slot = grade_run(trial.tel, report, render_mode="gpu", verify_rc=rc)
    slot.update(run_id=run_id, world_cpus=pair[0], agent_cpus=pair[1], recording=recording)
    renderer = slot["renderer"] = _renderer(trial.tel)
    if renderer["software"] or not renderer["device"] or not renderer["backend"]:
        slot["health_verdict"] = "INVALID"
        slot["reasons"].append("software_renderer" if renderer["software"] else "renderer_unverified")
    if not all(recording.get(k) for k in ("ok", "frames", "segments")):
        slot["health_verdict"] = "INVALID"
        slot["reasons"].append("missing_or_invalid_recording")
    if rc:
        slot["verify_stderr"] = out.with_suffix(".log").read_bytes()[-600:].decode(errors="replace")
    healthy = slot["health_verdict"] == "HEALTHY"
    atomic(
        out,
        {
            "backend": "native",
            "concurrency": 1,
            "mc_version": VERSION,
            "server_mode": "dedicated",
            "render_mode": "gpu",
            "world_cores_per_slot": None,
            "agent_cores_per_slot": None,
            "render_distance": 8,
            "elapsed_s": round(time.monotonic() - started, 2),
            "host_metrics": metrics,
            "all_healthy": healthy,
            "slots": [slot],
        },
    )
    if not healthy:
        raise RuntimeError(f"DEV42 preflight failed: {out}")
    return out
