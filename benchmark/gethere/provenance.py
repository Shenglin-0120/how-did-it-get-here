"""Read-only, sandbox-scoped file history and sampled process evidence on Linux."""

import ctypes
import hashlib
import os
import select
import stat
import struct
import subprocess
import threading
from pathlib import Path

from .match_clock import mono_ns

CLOSE_WRITE, MOVED_FROM, MOVED_TO, CREATE, DELETE = 8, 64, 128, 256, 512
ISDIR, OVERFLOW, IGNORED = 0x40000000, 0x4000, 0x8000
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
TMP = Path("/tmp")
TMP_CACHES = {".cache", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
TMP_DATA = frozenset(
    ".png .jpg .jpeg .webp .bmp .gif .ppm .pgm .raw .rgb .rgba .wav .pcm .mp4 .mkv .webm "
    ".pyc .pyo .npy .npz .o .rmeta .rlib".split()
)


def _skip_tmp(path):
    # Keep extensionless scripts and binaries. Only omit common bulk data in the sandbox tmpfs.
    return path.is_absolute() and (path.name in TMP_CACHES or path.suffix.lower() in TMP_DATA)


def _open(root, rel, *, directory=False):
    """Confine opens, including parents, to the offline workspace."""
    if Path(rel).is_absolute():
        raise ValueError("unsafe relative path")
    fd = os.open(".", DIRECTORY, dir_fd=root) if isinstance(root, int) else os.open(root, DIRECTORY)
    try:
        for piece in Path(rel).parts:
            if piece in ("..", "/"):
                raise ValueError("unsafe relative path")
            flags = DIRECTORY if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            new = os.open(piece, flags, dir_fd=fd)
            os.close(fd)
            fd = new
        return os.dup(fd)
    finally:
        os.close(fd)


def sandbox_scope(container):
    pid = int(
        subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Pid}}", container], timeout=5
        )
    )
    for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
        if line.startswith("0::/") and line != "0::/" and ".." not in line:
            p = Path("/sys/fs/cgroup") / line[4:] / "cgroup.procs"
            if p.is_file() and str(pid) in p.read_text().split():
                return p, pid
    return None, pid


def _sandbox_tmp(workspace, pid):
    """Pin the offline sandbox's private tmpfs, even through container removal."""
    root = os.open(f"/proc/{pid}/root", os.O_RDONLY | os.O_DIRECTORY)
    try:
        # Verify the bind mount before reading anything. Never fall back to host or CLI /tmp.
        mounted = os.stat("workspace", dir_fd=root, follow_symlinks=False)
        if not os.path.samestat(mounted, os.stat(workspace)):
            raise ValueError("Unexpected sandbox workspace")
        return os.open("tmp", DIRECTORY, dir_fd=root)
    finally:
        os.close(root)


class Workspace:
    def __init__(
        self, root, driver, journal, cgroup=None, *, sandbox_pid=None, sandbox_tmp=None, pids=None
    ):
        self.root, self.j = Path(root), journal
        self.blobs = Path(driver) / "objects"
        self.blobs.mkdir(exist_ok=True)
        self.pids = (lambda: set(cgroup.read_text().split())) if cgroup else pids
        self.sandbox_tmp = sandbox_tmp
        self.sandbox_pid = sandbox_pid
        self.tmp_fd = None
        self.done = threading.Event()
        self.threads = []
        self.versions = {}
        self.errors = 0
        self.watches = {}
        self.fd = -1
        self.index = {}
        self.proc_seen = {}
        self._missing = {}  # CLOSE_WRITE path, then MOVED_FROM cookie, until the queue drains.

    def _event(self, event, **kw):
        self.j.emit(event, concurrent_call=self.j.current_call, **kw)

    def _open(self, path, *, directory=False):
        if path.is_absolute():
            if self.tmp_fd is None:
                raise ValueError("No sandbox tmpfs")
            return _open(self.tmp_fd, path.relative_to(TMP), directory=directory)
        return _open(self.root, path, directory=directory)

    def _gap(self, path, why, observed=None):
        self.errors += 1
        if self.errors <= 100:
            ns, call = observed or (None, self.j.current_call)
            self.j.emit("trace_gap", ns=ns, concurrent_call=call, path=str(path), reason=str(why)[:160])

    def _capture(self, rel, reason):
        when = mono_ns()
        try:
            try:
                fd = self._open(rel)
            except FileNotFoundError as exc:
                # An atomic editor may have renamed its temporary file before we opened it.
                if reason != "close_write":
                    raise
                self._missing[rel] = (rel, str(exc), (when, self.j.current_call))
                return
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    return
                old = self.index.get(rel)
                key = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                if old == key:
                    return True
                if st.st_size > 128 * 1024 * 1024:
                    self._gap(rel, "single artifact >128 MiB; final workspace only")
                    return
                h = hashlib.sha256()
                tmp = self.blobs / ".writing"
                with tmp.open("wb") as f:
                    while chunk := os.read(fd, 256 * 1024):
                        h.update(chunk)
                        f.write(chunk)
                        if f.tell() > 128 * 1024 * 1024:
                            raise ValueError("growing file")
                after = os.fstat(fd)
                if st.st_mtime_ns != after.st_mtime_ns or after.st_size != st.st_size:
                    self._gap(rel, "concurrent write")
                    return
                ver = h.hexdigest()
                if (self.blobs / ver).exists():
                    tmp.unlink()
                else:
                    tmp.replace(self.blobs / ver)
                self.index[rel] = key
                prev = self.versions.get(rel)
                self.versions[rel] = ver
                if prev != ver:
                    self._event(
                        "file_version",
                        ns=when,
                        path=str(rel),
                        reason=reason,
                        sha256=ver,
                        previous=prev,
                        size=st.st_size,
                        executable=bool(st.st_mode & 0o111),
                    )
                return True
            finally:
                os.close(fd)
        except (OSError, ValueError) as err:
            self._gap(rel, err)

    def _scan(self, sub, watch, reason):
        fd = self._open(sub, directory=True)
        try:
            if watch:
                wd = self.lib.inotify_add_watch(
                    self.fd,
                    os.fsencode(f"/proc/self/fd/{fd}"),
                    CLOSE_WRITE | CREATE | MOVED_TO | MOVED_FROM | DELETE,
                )
                if wd < 0:
                    self._gap(sub, "inotify directory limit")
                else:
                    self.watches[wd] = sub
            with os.scandir(fd) as it:
                for e in it:
                    rel = sub / e.name
                    if _skip_tmp(rel):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        self._scan(rel, watch, reason)
                    elif e.is_file(follow_symlinks=False):
                        self._capture(rel, reason)
        finally:
            os.close(fd)

    def _flush_missing(self):
        for pending in self._missing.values():
            self._gap(*pending)
        self._missing.clear()

    def _drain(self, buf):
        pos = 0
        while pos < len(buf):
            wd, mask, cookie, length = struct.unpack_from("iIII", buf, pos)
            pos += 16
            name = os.fsdecode(buf[pos : pos + length].split(b"\0")[0])
            pos += length
            if mask & OVERFLOW:
                self._flush_missing()
                self._gap(".", "inotify queue overflow")
                continue
            if mask & IGNORED:
                self.watches.pop(wd, None)
                continue
            if wd not in self.watches or not name:
                continue
            rel = self.watches[wd] / name
            if _skip_tmp(rel):
                continue
            pending = self._missing.pop(rel, None)
            if pending:
                if mask & MOVED_FROM and cookie:
                    self._missing[cookie] = pending
                else:
                    self._gap(*pending)
            if mask & (MOVED_FROM | DELETE):
                self._event(
                    "file_unlink", path=str(rel), cookie=cookie, previous=self.versions.get(rel)
                )
                for path in list(self.versions):
                    if path == rel or (mask & ISDIR and rel in path.parents):
                        self.versions.pop(path, None)
                        self.index.pop(path, None)
            elif mask & ISDIR:
                try:
                    self._scan(rel, True, "directory_arrival")
                except OSError as err:
                    self._gap(rel, err)
            elif mask & (MOVED_TO | CLOSE_WRITE):
                if cookie:
                    self._event("file_move_in", path=str(rel), cookie=cookie)
                captured = self._capture(rel, "rename" if cookie else "close_write")
                if captured and mask & MOVED_TO and cookie:
                    self._missing.pop(cookie, None)
            elif mask & CREATE:
                self._event("file_create", path=str(rel))

    def _watch(self):
        try:
            while not self.done.is_set() or select.select([self.fd], [], [], 0)[0]:
                if select.select([self.fd], [], [], 0.05)[0]:
                    self._drain(os.read(self.fd, 65536))
                else:
                    self._flush_missing()
        except Exception as exc:
            self._gap(".", exc)
        finally:
            self._flush_missing()

    def _processes(self):
        # Restricted to the sandbox cgroup or dedicated UID. Never inspect host environment or CLI credentials.
        while not self.done.wait(0.02):
            try:
                current = self.pids()
            except OSError:
                if not self.done.is_set():
                    self._gap(".", "sandbox process scope gone")
                return
            for pid in list(self.proc_seen):
                if pid not in current:
                    self._event("process_no_longer_observed", pid=pid)
                    del self.proc_seen[pid]
            for pid in current:
                try:
                    p = Path("/proc") / pid
                    name = (p / "comm").read_text().strip()
                    if self.proc_seen.get(pid) == name:
                        continue
                    # Retain only references matching versioned workspace files, never full argv.
                    refs = {}
                    with (p / "cmdline").open("rb") as f:
                        for raw in f.read(8192).split(b"\0"):
                            if not raw or len(raw) > 512:
                                continue
                            rel = Path(os.fsdecode(raw).removeprefix("/workspace/"))
                            if rel in self.versions:
                                refs[str(rel)] = self.versions.get(rel)
                    if pid not in self.pids():
                        continue
                    self.proc_seen[pid] = name
                    self._event("process_observed", pid=pid, name=name, workspace_arguments=refs)
                except OSError:
                    continue

    def start(self):
        self.lib = ctypes.CDLL(None, use_errno=True)
        self.fd = self.lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self._scan(Path("."), True, "initial")
        if self.sandbox_pid is not None:
            self.tmp_fd = _sandbox_tmp(self.root, self.sandbox_pid)
        elif self.sandbox_tmp is not None:
            self.tmp_fd = os.open(self.sandbox_tmp, DIRECTORY)
        if self.tmp_fd is not None:
            self._scan(TMP, True, "initial")
        self._event(
            "trace_policy",
            process_sample_ms=20 if self.pids else None,
            sandbox_tmp=self.tmp_fd is not None,
            file_events="inotify",
            time_basis="observed_at_host",
        )
        for target in [self._watch, self._processes] if self.pids else [self._watch]:
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self):
        self.done.set()
        for t in self.threads:
            t.join()
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        try:
            self._scan(Path("."), False, "final")
            if self.tmp_fd is not None:
                self._scan(TMP, False, "final")
        finally:
            if self.tmp_fd is not None:
                os.close(self.tmp_fd)
                self.tmp_fd = None
            (self.blobs / ".writing").unlink(missing_ok=True)
        return dict(
            files=len(self.versions),
            tmp_files=sum(p.is_absolute() for p in self.versions),
            gaps=self.errors,
            process_sampling=bool(self.pids),
        )
