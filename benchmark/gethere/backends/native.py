"""Linux Native backend. One instance lease covers preflight and sequential trials."""

from __future__ import annotations

import contextlib
import contextvars
import ctypes
import fcntl
import grp
import json
import os
import platform
import pwd
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import adapters, seed_manager
from ..adapters.native import BINARIES, NativeCLI, preflight_cli
from ..evidence import atomic
from ..health import gpu
from . import sandbox
from .rootfs import RUST
from .world import BENCH, World, virtualgl

DEFAULT_BASE = Path("/var/lib/gethere-native")
LOCK = Path("/run/gethere-native.lock")
_LEASE = contextvars.ContextVar("native_instance", default=None)
PR_SET_CHILD_SUBREAPER, PR_GET_CHILD_SUBREAPER = 36, 37


def _metadata(base):
    """Resolve a moved image's cache without rewriting its launch manifest."""
    cache = (base / "mc_cache").resolve()
    path = cache / "versions" / seed_manager.VERSION / "launch_meta.json"
    meta = json.loads(path.read_bytes())
    old = Path(meta["assets_dir"]).parent
    if not old.is_absolute() or old == Path("/") or meta["version"] != seed_manager.VERSION:
        raise ValueError(f"Invalid Minecraft cache: {path}")
    for key in ("server_jar", "client_jar", "assets_dir", "natives_dir", "java_bin", "classpath"):
        meta[key] = meta[key].replace(str(old) + "/", str(cache) + "/")
    if os.getenv("GETHERE_JAVA"):
        meta["java_bin"] = os.environ["GETHERE_JAVA"]
    elif os.getenv("JAVA_HOME"):
        meta["java_bin"] = str(Path(os.environ["JAVA_HOME"]) / "bin/java")
    for key in ("server_jar", "client_jar", "assets_dir", "natives_dir", "java_bin"):
        if not Path(meta[key]).exists():
            raise FileNotFoundError(meta[key])
    return meta


def local_template(base, seed=None):
    with tempfile.TemporaryDirectory(dir=base) as temp:
        path = Path(temp) / "launch_meta.json"
        atomic(path, _metadata(base))
        return seed_manager.local_template(base, seed, launch_meta=path)


def check_adapter(name, config):
    if name == "smoke":
        return adapters.preflight(name, config)
    return preflight_cli(name, config)


def check(base, settings):
    """Readiness inventory only. Never run a model, generate a world or start X11."""
    programs = (
        "Xvfb",
        "xauth",
        "xdpyinfo",
        "pactl",
        "pulseaudio",
        "taskset",
        "readelf",
        "ffmpeg",
        "ffprobe",
        "nvidia-smi",
    )
    paths = [BENCH / "native" / name for name in ("input_d", "capture_d", "audio_d")]
    paths.extend(
        [
            Path("/usr/bin/timeout"),
            RUST / "bin/cargo",
            RUST / "bin/rustc",
            Path("/opt/toolchain/vendor"),
            Path("/opt/python"),
            Path("/opt/venv/bin/python3"),
        ]
    )
    missing = [name for name in programs if not shutil.which(name)]
    try:
        virtualgl()
    except (OSError, ValueError) as exc:
        missing.append(str(exc))
    missing.extend(str(p) for p in paths if not os.access(p, os.X_OK))
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.geteuid():
        missing.append("Linux x86_64 root")
    else:
        try:
            ctypes.CDLL("libseccomp.so.2")
        except OSError:
            missing.append("libseccomp.so.2")
        try:
            encoders = subprocess.check_output(
                ["ffmpeg", "-hide_banner", "-encoders"],
                text=True,
                timeout=8,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            encoders = ""
        if "libopus" not in encoders:
            missing.append("libopus")
        if "av1_nvenc" not in encoders and "libx264" not in encoders:
            missing.append("av1_nvenc or libx264")
    try:
        _metadata(base)
    except (OSError, ValueError, KeyError):
        missing.append("Minecraft cache or Java")
    agents = {}
    for name in BINARIES.keys() & settings.keys():
        try:
            agents[name] = check_adapter(name, settings[name])
        except (OSError, ValueError, KeyError) as exc:
            agents[name] = dict(ok=False, error=type(exc).__name__)
    load = gpu()
    return dict(
        backend="native",
        missing=missing,
        agents=agents,
        gpu=load,
        ok=not missing and bool(load) and all(a["ok"] for a in agents.values()),
    )


def make_run_dir(path):
    # UIDs can traverse to their own private child without listing other runs.
    path.mkdir(mode=0o711)
    path.chmod(0o711)


@contextlib.contextmanager
def instance(base):
    """Hold a single lease across preflight, the queue and any smoke continuation."""
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.geteuid():
        raise PermissionError("Native execution requires Linux x86_64 root")
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid or st.st_mode & 0o022:
            raise PermissionError("Unsafe native instance lock")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("A native trial is already active on this instance") from exc
        for directory in (base, base / "runs", base / "stage"):
            if not directory.exists():
                make_run_dir(directory)
            st = directory.lstat()
            if (
                not stat.S_ISDIR(st.st_mode)
                or st.st_uid
                or st.st_mode & 0o022
                or not st.st_mode & 1
            ):
                raise PermissionError(f"Need a root-owned traversable directory: {directory}")
        libc = ctypes.CDLL(None, use_errno=True)
        prior = ctypes.c_int()
        # Reap orphaned descendants by reserved UID, never by a global waitpid.
        if libc.prctl(PR_GET_CHILD_SUBREAPER, ctypes.byref(prior), 0, 0, 0) or libc.prctl(
            PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0
        ):
            raise OSError(ctypes.get_errno(), "Cannot enable child subreaper")
        mask = os.umask(0o077)
        token = _LEASE.set(base)
        try:
            yield
        finally:
            _LEASE.reset(token)
            os.umask(mask)
            libc.prctl(PR_SET_CHILD_SUBREAPER, prior.value, 0, 0, 0)


def _uids():
    """Use unused numeric user/group pairs outside the regular account range."""
    reserved = set()
    while len(reserved) < 3:
        uid = 100_000 + secrets.randbelow(2**30)
        try:
            pwd.getpwuid(uid)
            continue
        except KeyError:
            pass
        try:
            grp.getgrgid(uid)
            continue
        except KeyError:
            pass
        if next(sandbox.processes(uid), None) is None:
            reserved.add(uid)
    return tuple(reserved)


class NativeBackend:
    def __init__(self, trial):
        if _LEASE.get() != trial.base:
            raise RuntimeError("Acquire native.instance(base) before creating a trial")
        self.trial = trial
        world, agent, self.cli_uid = _uids()
        self.world = World(trial, uid=world, cpus=trial.cpu_pair[0])
        self.sandbox = sandbox.Sandbox(trial.root, agent, trial.cpu_pair[1])

    def adapter(self):
        t = self.trial
        options = dict(config=t.config, stage=t.stage, logs=t.logs)
        if t.agent == "smoke":
            return adapters.create_adapter(t.agent, **options)
        return NativeCLI(t.agent, **options, uid=self.cli_uid)

    def start(self, on_ready):
        t = self.trial
        self.sandbox.stage()
        clock = self.world.start()
        self.sandbox.prepare()
        checks = self.sandbox.check()
        if not checks["ok"] or checks["cpus"] != sorted(map(int, t.cpu_pair[1].split(","))):
            raise RuntimeError("Native sandbox failed verification")
        on_ready()
        if t.cancel.is_set() or self.world.proc.poll() is not None:
            raise RuntimeError("Native boot interrupted")
        info = dict(
            backend="native",
            run_id=t.id,
            run_dir=str(t.root),
            ipc_dir=str(t.root / "ipc"),
            telem_dir=str(t.tel),
            clock_shm=str(clock.path),
            boot_ready=self.world.ready,
            world_cpus=t.cpu_pair[0],
            agent_cpus=t.cpu_pair[1],
            budget_s=t.budget,
            server_mode="dedicated",
            sandbox=checks,
            clock_start=clock.start_running("agent_released"),
        )
        atomic(t.root / "run_meta.json", info)
        return info

    def pids(self):
        return {str(pid) for pid in sandbox.processes(self.sandbox.uid)}

    def close(self):
        with contextlib.ExitStack() as cleanup:
            cleanup.callback(sandbox.drain, self.cli_uid)
            cleanup.callback(sandbox.drain, self.world.uid)
            cleanup.callback(self.sandbox.close)
