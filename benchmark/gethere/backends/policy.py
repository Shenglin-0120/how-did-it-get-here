"""Trusted single-threaded launcher for Linux Native development commands.

Invoked with isolated Python, never as a preexec_fn. Nothing from the workspace
is imported here. The final exec gets a fresh environment and one input stream.
"""

import ctypes as C
import errno
import json
import os
import resource
import socket
import sys
from pathlib import Path

# Block addressed sockets, privilege transitions and changes to assigned CPUs.
DENY = """
socket connect bind listen accept accept4
sched_setaffinity sched_setattr sched_setscheduler sched_setparam setpriority ioprio_set
io_uring_setup io_uring_enter io_uring_register unshare setns mount umount2 pivot_root chroot
ptrace process_vm_readv process_vm_writev open_by_handle_at bpf perf_event_open
keyctl add_key request_key shmget shmat shmctl semget semctl semop msgget msgsnd msgrcv msgctl
"""


class Compare(C.Structure):
    _fields_ = [("arg", C.c_uint), ("op", C.c_uint), ("a", C.c_uint64), ("b", C.c_uint64)]


def _filter():
    lib = C.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = C.c_void_p
    add = lib.seccomp_rule_add_array
    add.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_uint, C.POINTER(Compare)]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [C.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("seccomp_init failed")

    def deny(name, test=None, code=errno.EPERM):
        nr = lib.seccomp_syscall_resolve_name(name.encode())
        if nr < 0 or add(
            ctx, 0x50000 | code, nr, int(test is not None), C.byref(test) if test else None
        ):
            raise RuntimeError(f"Cannot restrict {name}")

    try:
        for name in DENY.split():
            deny(name)
        # Rust launches compilers with unnamed AF_UNIX socket pairs. Disallow
        # datagrams and every other family. The low 4 bits hold the socket type.
        deny("socketpair", Compare(0, 1, socket.AF_UNIX, 0))  # SCMP_CMP_NE
        for kind in range(16):
            if kind not in (socket.SOCK_STREAM, socket.SOCK_SEQPACKET):
                deny("socketpair", Compare(1, 7, 15, kind))  # SCMP_CMP_MASKED_EQ
        # libc can fall back to clone, whose namespace flags are inspectable.
        deny("clone3", code=errno.ENOSYS)
        for bit in (17, 25, 26, 27, 28, 29, 30):
            deny("clone", Compare(0, 7, 1 << bit, 1 << bit))
        if lib.seccomp_load(ctx):
            raise RuntimeError("seccomp_load failed")
    finally:
        lib.seccomp_release(ctx)


def _drop(uid):
    os.setgroups([])
    os.setresgid(uid, uid, uid)
    os.setresuid(uid, uid, uid)
    libc = C.CDLL(None, use_errno=True)
    caps = (C.c_uint32 * 6)()
    hdr = (C.c_uint32 * 2)(0x20080522, 0)
    if (
        os.getresuid() != (uid,) * 3
        or os.getresgid() != (uid,) * 3
        or os.getgroups()
        or libc.capget(hdr, caps)
        or any(caps)
        or libc.prctl(38, 1, 0, 0, 0)
        or libc.prctl(39, 0, 0, 0, 0) != 1
    ):
        raise RuntimeError("Failed to drop privileges or set no_new_privs")
    for kind, limit in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NPROC, 256),
        (resource.RLIMIT_FSIZE, 512 << 20),
        (resource.RLIMIT_NOFILE, 1024),
        (resource.RLIMIT_AS, 4 << 30),
    ):
        hard = resource.getrlimit(kind)[1]
        cap = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
        resource.setrlimit(kind, (cap, cap))
    _filter()


def launch(jail, uid, environment, *argv):
    uid = int(uid)
    if uid <= 0 or os.geteuid() or not argv:
        raise ValueError("Need root launcher, dedicated non-root UID and command")
    env = json.loads(environment)
    os.environ.clear()
    os.umask(0o077)
    # Popen uses close_fds=True. Explicitly seal any other inherited descriptors.
    os.closerange(3, 1 << 20)
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(2)
        channel.connect(str(Path(jail).parent / "ipc/input.sock"))
        channel.settimeout(None)
        channel.set_inheritable(True)
        env["GETHERE_INPUT_FD"] = str(channel.fileno())
        os.chroot(jail)
        os.chdir("/workspace")
        _drop(uid)
        os.execve(argv[0], argv, env)


if __name__ == "__main__":
    launch(*sys.argv[1:])
