"""Offline command runner for a dedicated Linux Native instance.

The operator owns the trial directory and reserves a private UID until close().
A chroot and process limits cannot replace per-trial namespaces and cgroups.
"""

import contextlib
import ctypes
import json
import os
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import rootfs

# Execute through the same timeout, shell, Python and SDK as a live command.
# Never import from a possibly restored workspace during this check.
_CHECK = r"""
import ctypes, errno, json, os, socket, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/opt/sandbox_kit/python")
from gethere_client import GetHereClient

def denied(action, expected):
    try:
        action()
    except OSError as exc:
        return exc.errno == expected
    return False

lib = ctypes.CDLL(None, use_errno=True)
cpus = os.sched_getaffinity(0)
ipc = Path("/run/gethere/ipc")
tests = dict(
    uid=os.getresuid() == os.getresgid() == (int(sys.argv[1]),) * 3 and not os.getgroups(),
    no_new_privs=lib.prctl(39, 0, 0, 0, 0) == 1,
    seccomp=lib.prctl(21, 0, 0, 0, 0) == 2,
    socket=denied(lambda: socket.socket(socket.AF_UNIX).close(), errno.EPERM),
    network=denied(lambda: socket.socket(socket.AF_INET).close(), errno.EPERM),
    ipv6=denied(lambda: socket.socket(socket.AF_INET6).close(), errno.EPERM),
    datagram=denied(lambda: socket.socketpair(type=socket.SOCK_DGRAM), errno.EPERM),
    connect=lib.connect(-1, None, 0) == -1 and ctypes.get_errno() == errno.EPERM,
    affinity=denied(lambda: os.sched_setaffinity(0, cpus), errno.EPERM),
    private=not any(Path(p).exists() for p in ("/proc", "/sys", "/root", "/world_state")),
    root_read_only=denied(lambda: tempfile.TemporaryFile(dir="/"), errno.EACCES),
    devices=sorted(os.listdir(ipc)) == ["audio.shm", "fb.shm"],
)
for kind in (socket.SOCK_STREAM, socket.SOCK_SEQPACKET):
    a, b = socket.socketpair(type=kind)
    with a, b:
        a.sendall(b"x")
        tests[kind.name] = b.recv(1) == b"x"
for name in ("fb.shm", "audio.shm"):
    tests[name] = denied(lambda: (ipc / name).open("r+b").close(), errno.EACCES)
for folder in ("/workspace", "/tmp"):
    with tempfile.TemporaryFile(dir=folder) as f:
        f.write(b"x")
        f.seek(0)
        tests[folder] = f.read() == b"x"
device = GetHereClient()
device._sock.settimeout(2)
tests["frame"] = device.read_frame_header()["magic"] == 0x47484642
tests["audio"] = device.read_audio_header()["magic"] == 0x47484155
tests["input"] = device.send({"op":"ping"}).get("ok") is True
for tool in ("gcc", "g++", "rustc", "cargo"):
    tests[tool] = subprocess.run(
        [tool, "--version"], cwd="/tmp", stdout=subprocess.DEVNULL, check=False
    ).returncode == 0
print(json.dumps(dict(ok=all(tests.values()), checks=tests, cpus=sorted(cpus))))
"""


def _pidfd_syscall(number, *args):
    # Some standalone Python builds omit pidfd APIs despite kernel support.
    # These syscall numbers come from Linux x86-64 asm/unistd_64.h.
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        raise NotImplementedError("Requires native pidfd APIs or Linux x86-64")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    result = libc.syscall(number, *args)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def _pidfd_open(pid):
    if hasattr(os, "pidfd_open"):
        return os.pidfd_open(pid)
    return _pidfd_syscall(434, pid, 0)


def _pidfd_signal(fd, sig):
    if hasattr(signal, "pidfd_send_signal"):
        signal.pidfd_send_signal(fd, sig)
    else:
        _pidfd_syscall(424, fd, int(sig), None, 0)


def _owned(pid, uid):
    try:
        with Path(f"/proc/{pid}/status").open(errors="replace") as status:
            for row in status:
                if row.startswith("Uid:"):
                    return row.split()[1:] == [str(uid)] * 4
    except (FileNotFoundError, ProcessLookupError):
        return False
    raise RuntimeError("Cannot establish process ownership")


def processes(uid):
    """Iterate visible PIDs whose four Linux UIDs match the reserved account."""
    for entry in Path("/proc").glob("[0-9]*"):
        if _owned(entry.name, uid):
            yield int(entry.name)


def drain(uid):
    """Signal only a pinned PID whose UID still matches the reserved account."""
    if type(uid) is not int or uid <= 0 or uid == os.geteuid():
        raise ValueError("Refusing to drain root or the operator account")
    end = time.monotonic() + 3
    while pids := list(processes(uid)):
        if time.monotonic() > end:
            raise RuntimeError(f"Sandbox UID {uid} still has processes")
        for pid in pids:
            with contextlib.suppress(ProcessLookupError, FileNotFoundError):
                fd = _pidfd_open(pid)
                try:
                    if not _owned(pid, uid):
                        continue
                    _pidfd_signal(fd, signal.SIGKILL)
                    with contextlib.suppress(ChildProcessError):
                        os.waitpid(pid, os.WNOHANG)
                finally:
                    os.close(fd)
        time.sleep(0.03)


def _feed(fd, stop):
    # A private FIFO for Python builds using /dev/urandom. No host device nodes.
    try:
        while not stop.is_set():
            if select.select([], [fd], [], 0.1)[1]:
                os.write(fd, os.urandom(4096))
    finally:
        os.close(fd)


def _claim(workspace, uid):
    # Restored checkpoints have regular files only. Never chown a link target.
    for path in (workspace, *workspace.rglob("*")):
        st = path.lstat()
        if not (stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)):
            raise ValueError("Unexpected workspace link or special file")
        os.chown(path, uid, uid, follow_symlinks=False)


class Sandbox:
    """One private, disposable toolchain and one persistent workspace per trial."""

    def __init__(self, root: Path, uid: int, cpus: str):
        if type(uid) is not int or uid <= 0 or not cpus:
            raise ValueError("Require a dedicated non-root UID and CPU list")
        self.root, self.uid, self.cpus = Path(root).resolve(), uid, cpus
        self.jail = self._rng = self._prefix = None
        self._env = None
        self._stop = threading.Event()

    @property
    def workspace(self):
        return self.jail / "workspace" if self.jail else self.root / "agent_workspace"

    @property
    def tmp(self):
        return self.jail / "tmp"

    @property
    def command(self) -> list[str]:
        if not self._prefix:
            raise RuntimeError("Sandbox not prepared")
        return self._prefix.copy()

    def stage(self):
        """Build the read-only root before the world starts ticking."""
        if sys.platform != "linux" or os.geteuid() or self.jail or self._stop.is_set():
            raise RuntimeError("Require a fresh Linux Native sandbox under root")
        if next(processes(self.uid), None) is not None:
            raise RuntimeError("Sandbox UID is busy")
        fd = _pidfd_open(os.getpid())
        try:
            _pidfd_signal(fd, 0)
        finally:
            os.close(fd)
        self.jail = Path(tempfile.mkdtemp(prefix=".offline-", dir=self.root))
        try:
            self._env = rootfs.stage(self.jail)
        except BaseException:
            self.close()
            raise

    def prepare(self):
        """Attach a fresh world and restore the existing workspace, if any."""
        if not self.jail:
            self.stage()
        if self._prefix or self._stop.is_set():
            raise RuntimeError("Sandbox already used")
        saved = self.root / "agent_workspace"
        try:
            if next(processes(self.uid), None) is not None:
                raise RuntimeError("Sandbox UID became busy")
            if os.path.lexists(saved):
                if not stat.S_ISDIR(saved.lstat().st_mode):
                    raise ValueError("Invalid restored workspace")
                saved.rename(self.workspace)
            else:
                self.workspace.mkdir()
            _claim(self.workspace, self.uid)
            self.tmp.mkdir(mode=0o700)
            os.chown(self.tmp, self.uid, self.uid)
            private = self.jail / "run/gethere/ipc"
            private.mkdir(parents=True)
            for directory in (private, private.parent, private.parent.parent):
                directory.chmod(0o755)
            ipc = self.root / "ipc"
            for name in ("fb.shm", "audio.shm"):
                source = ipc / name
                st = source.lstat()
                if (
                    not stat.S_ISREG(st.st_mode)
                    or st.st_uid == self.uid
                    or st.st_mode & 0o022
                    or not st.st_mode & 0o004
                ):
                    raise ValueError(f"Invalid world device {name}")
                os.link(source, private / name, follow_symlinks=False)
            if not stat.S_ISSOCK((ipc / "input.sock").lstat().st_mode):
                raise ValueError("Expected the world input socket")
            dev = self.jail / "dev"
            dev.mkdir()
            dev.chmod(0o755)
            (dev / "null").touch()
            (dev / "null").chmod(0o666)
            os.mkfifo(dev / "urandom", mode=0o600)
            fd = os.open(dev / "urandom", os.O_RDWR | os.O_NONBLOCK)
            try:
                os.fchmod(fd, 0o444)
                feeder = threading.Thread(target=_feed, args=(fd, self._stop), daemon=True)
                feeder.start()
            except BaseException:
                os.close(fd)
                raise
            self._rng = feeder
            # The host's other accounts cannot enter the jail or read its IPC.
            os.chown(self.jail, 0, self.uid)
            self.jail.chmod(0o750)
            self._prefix = [
                "/usr/bin/taskset",
                "-c",
                self.cpus,
                sys.executable,
                "-ISB",
                str(Path(__file__).with_name("policy.py").resolve()),
                str(self.jail),
                str(self.uid),
                json.dumps(self._env),
            ]
        except BaseException:
            self.close()
            raise

    def check(self) -> dict:
        result = subprocess.run(
            self.command
            + [
                "/usr/bin/timeout",
                "-k",
                "1",
                "12",
                "/bin/bash",
                "-c",
                'exec /opt/venv/bin/python3 -IB -c "$1" "$2"',
                "check",
                _CHECK,
                str(self.uid),
            ],
            stdin=subprocess.DEVNULL,
            check=False,
            capture_output=True,
            text=True,
            timeout=16,
        )
        if result.returncode:
            raise RuntimeError(
                f"Sandbox preflight exit {result.returncode}: {result.stderr[-600:]}"
            )
        report = json.loads(result.stdout)
        if not report["ok"]:
            raise RuntimeError(f"Sandbox preflight failed: {report['checks']}")
        return report

    def stop(self):
        """Quiesce background writers before the last trace scan and checkpoint."""
        if self._prefix:
            drain(self.uid)
            self._prefix = None

    def close(self):
        if self.jail is None:
            return
        self._stop.set()
        if self._rng:
            self._rng.join(2)
            if self._rng.is_alive():
                raise RuntimeError("Sandbox random feeder did not stop")
            self._rng = None
        self.stop()
        if self.workspace.exists():
            saved = self.root / "agent_workspace"
            if os.path.lexists(saved):
                raise FileExistsError(saved)
            self.workspace.rename(saved)
        shutil.rmtree(self.jail)
        self.jail = None
