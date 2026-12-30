"""Trusted Linux world process. The trial releases the clock after sandbox setup."""

from __future__ import annotations

import contextlib
import mmap
import os
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from ..match_clock import STOP_MANUAL, MatchClock
from ..seed_manager import VERSION

BENCH = Path(__file__).resolve().parents[2]


def virtualgl():
    """Only the native game client may opt into EGL presentation on headless hosts."""
    mode = os.getenv("GETHERE_NATIVE_GRAPHICS", "default")
    if mode == "default":
        return None
    if mode != "virtualgl":
        raise ValueError("GETHERE_NATIVE_GRAPHICS must be default or virtualgl")
    launcher = shutil.which("vglrun")
    if not launcher:
        raise FileNotFoundError("VirtualGL requested but vglrun is not on PATH")
    return os.path.abspath(launcher)


def _copy_private(source: Path, dest: Path, uid: int):
    """Make an independent writable copy, including from root-only checkpoints."""
    if source.is_symlink():
        raise ValueError(f"Unexpected link in world: {source}")
    if source.is_dir():
        dest.mkdir(mode=0o700)
        for item in source.iterdir():
            _copy_private(item, dest / item.name, uid)
    elif source.is_file():
        shutil.copyfile(source, dest)
        dest.chmod(0o600)
    else:
        raise ValueError(f"Missing or nonregular world file: {source}")
    os.chown(dest, uid, uid)


def _hud(path: Path, *, rejoined: bool):
    """Read the published BGRA slot without sending any input, even on a death screen."""
    if not path.is_file() or path.stat().st_size < 128:
        return None
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        hdr = struct.unpack_from("<8I8Q", buf)
        w, h, slot, seq = hdr[2], hdr[3], hdr[9], hdr[10]
        if hdr[0] != 0x47484642 or (w, h) != (1280, 720) or slot >= hdr[5] or seq < 2:
            return None
        offset = 128 + slot * w * h * 4
        if offset + w * h * 4 > len(buf):
            return None

        def rgb(x, y):
            i = offset + (y * w + x) * 4
            return buf[i : i + 3][::-1]

        # GUI scale 3. Count centres with black outlines, not red background pixels
        # (a mushroom behind the hotbar can dwarf the heart area).
        hearts = 0
        for x in range(379, 619, 24):
            r, g, b = rgb(x, 613)
            if r > 180 and max(g, b) < 60 and max(rgb(x - 12, 613) + rgb(x, 628)) < 45:
                hearts += 1
        detector = "survival_hearts"
        if hearts < 6:
            if not rejoined:
                return None
            # A continuation may have low HP or different GUI settings. Still
            # exclude the red Mojang splash screen after the server logs a join.
            samples = [rgb(x, y) for y in range(40, h // 2, 60) for x in range(80, w - 80, 120)]
            r, g, b = (sum(c) / len(samples) for c in zip(*samples))
            if r > 180 and max(g, b) < 70:
                return None
            detector = "rejoin_fallback"
        return {"ready": True, "detector": detector, "hearts": hearts, "new_frame_seq": seq}


def _stop(proc):
    if proc.poll() is None:
        # Only signal Bash first. It flushes the dedicated server before the
        # judge reconciles the final save, then stops the sidecars.
        proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=30)
    # Boot may have failed before the shell installed its signal handler.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        if sig == signal.SIGTERM:
            time.sleep(0.3)
    proc.wait(timeout=5)


class World:
    def __init__(self, trial, *, uid: int, cpus: str):
        if type(uid) is not int or uid <= 0:
            raise ValueError("World requires its own non-root UID and GID")
        self.trial = trial
        self.uid, self.cpus = uid, cpus
        self.state = trial.root / "world_state"
        self.tel = trial.tel
        self.ipc = trial.root / "ipc"
        self.proc = self.clock = self._runtime = None
        self.ready = {}

    def _prepare(self):
        trial = self.trial
        if len(os.fsencode(self.tel / "judge.sock")) >= 108:
            raise ValueError("Use a shorter base directory for Linux Unix sockets")
        if not (trial.seed / "level.dat").is_file():
            raise ValueError("Missing world template")
        for directory in (self.state, self.tel, self.ipc, self.state / "dedicated_server"):
            directory.mkdir(mode=0o700)
            os.chown(directory, self.uid, self.uid)
        _copy_private(trial.seed, self.state / "dedicated_server/world", self.uid)
        if trial.resume:
            resume = self.state / "resume"
            resume.mkdir(mode=0o700)
            (resume / "game").mkdir(mode=0o700)
            for name in ("baseline.json", "game/options.txt", "game/debug-profile.json"):
                source = trial.resume / name
                if name != "game/debug-profile.json" or source.exists():
                    _copy_private(source, resume / name, self.uid)
            for directory in (resume / "game", resume):
                os.chown(directory, self.uid, self.uid)
        self.clock = MatchClock(
            self.tel / "clock.shm", writable=True, budget_ms=trial.budget * 1000
        )
        self.clock.path.chmod(0o644)  # root writes, world reads even under a restrictive umask
        self._runtime = tempfile.TemporaryDirectory(prefix="gh-", dir="/tmp")
        tmp = Path(self._runtime.name)
        os.chown(tmp, self.uid, self.uid)
        return tmp

    def _environment(self, tmp):
        # No proxy, login environment, credentials, or inherited JVM options.
        keep = (
            "PATH",
            "LD_LIBRARY_PATH",
            "LANG",
            "LC_ALL",
            "VK_DRIVER_FILES",
            "VK_ICD_FILENAMES",
            "NVIDIA_VISIBLE_DEVICES",
            "CUDA_VISIBLE_DEVICES",
            "__GLX_VENDOR_LIBRARY_NAME",
            "XDG_DATA_DIRS",
            "LP_NUM_THREADS",
            "ALSOFT_CONF",
        )
        env = {k: os.environ[k] for k in keep if k in os.environ}
        if launcher := virtualgl():
            env["GH_VGLRUN"] = launcher
        cache = (self.trial.base / "mc_cache").resolve()
        java = os.getenv("GETHERE_JAVA")
        if not java and os.getenv("JAVA_HOME"):
            java = str(Path(os.environ["JAVA_HOME"]) / "bin/java")
        if java:
            env["GH_JAVA"] = java
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env.update(
            HOME=str(tmp),
            TMPDIR=str(tmp),
            USER="gethere",
            LOGNAME="gethere",
            PYTHONPATH=str(BENCH),
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONNOUSERSITE="1",
            GH_RUNTIME=str(tmp),
            GH_BENCH=str(BENCH),
            GH_PORT=str(port),
            GH_SERVER=str(self.state / "dedicated_server"),
            GH_SERVER_POLLS="450",
            GH_RESUME=str(self.state / "resume"),
            GH_CACHE=str(cache),
            DISPLAY_NUM=str(100 + secrets.randbelow(8000)),
            XAUTHORITY=str(tmp / "Xauthority"),
            MC_META=str(cache / "versions" / VERSION / "launch_meta.json"),
            GAME_DIR=str(self.state / "game"),
            IPC_DIR=str(self.ipc),
            TELEM_DIR=str(self.tel),
            GRAPH_PATH=str(self.state / "advancement_graph.json"),
            BUDGET_MS=str(self.trial.budget * 1000),
            TARGET_ADVANCEMENTS=self.trial.target,
            SERVER_MODE="dedicated",
            RENDER_MODE="gpu",
            ALLOW_F3="1",
            MC_MAX_FPS="80",
            MC_RENDER_DISTANCE="8",
            MC_SIM_DISTANCE="6",
            GUI_SCALE="3",
        )
        return env

    def start(self):
        if self.trial.cancel.is_set():
            raise InterruptedError("World boot cancelled")
        try:
            tmp = self._prepare()
            env = self._environment(tmp)
            opts = {
                "cwd": self.state,
                "env": env,
                "user": self.uid,
                "group": self.uid,
                "extra_groups": (),
                "umask": 0o077,
                "start_new_session": True,
            }
            with (self.tel / "world.log").open("xb") as log:
                # Pass the cookie on stdin, never through the process list.
                subprocess.run(
                    ["xauth", "-f", env["XAUTHORITY"]],
                    input=f"add :{env['DISPLAY_NUM']} . {secrets.token_hex(16)}\n".encode(),
                    check=True,
                    timeout=10,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **opts,
                )
                self.proc = subprocess.Popen(
                    [
                        "taskset",
                        "--cpu-list",
                        self.cpus,
                        "bash",
                        BENCH / "docker/entrypoint_world.sh",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **opts,
                )
            self.ready = self._wait_ready()
            # The writers already own writable mappings. Hard links or mounts
            # into the other UID's sandbox must expose observation data only.
            for name in ("fb.shm", "audio.shm"):
                (self.ipc / name).chmod(0o444)
            self.clock.set_ready("native_hud")
            return self.clock
        except BaseException:
            self.close(STOP_MANUAL)
            raise

    def _wait_ready(self, timeout=180):
        boot = time.monotonic()
        joined = None
        server = self.tel / "server_stdout.log"
        while time.monotonic() - boot < timeout:
            if self.trial.cancel.wait(0.1):
                raise InterruptedError("World boot cancelled")
            if self.proc.poll() is not None:
                raise RuntimeError(f"World stopped during boot. Inspect {self.tel}")
            if joined is None:
                if not server.exists() or "GetHereAgent joined the game" not in server.read_text(
                    errors="replace"
                ):
                    continue
                joined = time.monotonic()
            if not (
                (self.tel / "judge.sock").is_socket()
                and (self.ipc / "input.sock").is_socket()
                and (self.ipc / "audio.shm").is_file()
            ):
                continue
            rejoined = self.trial.resume is not None and time.monotonic() - joined >= 2
            hud = _hud(self.ipc / "fb.shm", rejoined=rejoined)
            if hud:
                return dict(
                    hud, boot_s=round(time.monotonic() - boot, 2), joined_s=round(joined - boot, 2)
                )
        raise TimeoutError(f"Survival HUD not ready. Inspect {self.tel}")

    def close(self, stop_reason):
        # Register cleanup in reverse order so a clock/log error cannot strand
        # a process group, open mapping or private X11/PulseAudio directory.
        with contextlib.ExitStack() as cleanup:
            if self._runtime:
                cleanup.callback(self._runtime.cleanup)
                self._runtime = None
            clock, self.clock = self.clock, None
            if clock:
                cleanup.callback(clock.close)
                cleanup.callback(clock.set_finished, "native_stop_complete")
            if self.proc:
                cleanup.callback(_stop, self.proc)
                self.proc = None
            if clock:
                clock.freeze_timeout(stop_reason, "native_stop")
                clock.set_settling("native_flush")
