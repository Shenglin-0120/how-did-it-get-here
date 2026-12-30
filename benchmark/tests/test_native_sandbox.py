"""Offline sandbox controls. Privileged operations are mocked in host tests."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere.backends import policy, sandbox


@unittest.skipUnless(sys.platform == "linux", "requires Linux seccomp")
class NativeFilterTests(unittest.TestCase):
    def test_filter_in_child_preserves_private_streams_and_blocks_network(self):
        # Never install the irreversible filter in the test runner.
        code = """
import errno, os, runpy, socket, sys
module = runpy.run_path(sys.argv[1])
left, right = socket.socketpair()
module['_filter']()
with left, right:
    left.sendall(b'x')
    assert right.recv(1) == b'x'
for kind in (socket.SOCK_STREAM, socket.SOCK_SEQPACKET):
    a, b = socket.socketpair(type=kind)
    a.close()
    b.close()
for fn in (
    lambda: socket.socket(socket.AF_UNIX),
    lambda: socket.socket(socket.AF_INET),
    lambda: socket.socketpair(type=socket.SOCK_DGRAM),
    lambda: os.sched_setaffinity(0, os.sched_getaffinity(0)),
):
    try:
        fn()
    except PermissionError as exc:
        assert exc.errno == errno.EPERM
    else:
        raise AssertionError("policy violation")
"""
        subprocess.run([sys.executable, "-ISB", "-c", code, policy.__file__], check=True, timeout=5)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.ipc = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp")))
        (self.ipc / "fb.shm").write_bytes(bytes(128))
        (self.ipc / "audio.shm").write_bytes(bytes(128))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("GETHERE_INPUT_FD", None)
        # Driver transport itself needs no third-party package.
        with patch.dict(sys.modules, {"numpy": Mock()}):
            from sandbox_kit.python.gethere_client import GetHereClient
        self.client = GetHereClient

    def test_preconnected_stream_can_be_reopened_without_creating_sockets(self):
        supplied, peer = socket.socketpair()
        with supplied, peer:
            peer.settimeout(1)
            os.environ["GETHERE_INPUT_FD"] = str(supplied.fileno())
            for _ in range(2):
                with patch.object(socket.socket, "connect", side_effect=AssertionError):
                    client = self.client(self.ipc)
                peer.sendall(b'{"ok":true}\n{"ok":true}\n')
                self.assertTrue(client.send({"op": "ping"})["ok"])
                client.close()
                self.assertIn(b"release_all", peer.recv(1024))
                self.assertGreaterEqual(supplied.fileno(), 0)

    def test_regular_socket_path_stays_the_default(self):
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(self.ipc / "input.sock"))
            server.listen()
            server.settimeout(1)
            client = self.client(self.ipc)
            conn, _ = server.accept()
            with conn:
                conn.sendall(b'{"ok":true}\n')
                client.close()
                self.assertIn(b"release_all", conn.recv(1024))


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.box = sandbox.Sandbox(self.root, 55131, "1,3")
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.enterContext(patch.object(os, "geteuid", return_value=0))
        self.enterContext(patch.object(os, "chown"))
        self.enterContext(patch.object(sandbox, "processes", side_effect=lambda uid: iter(())))
        self.stage = self.enterContext(
            patch.object(sandbox.rootfs, "stage", return_value={"PATH": "/usr/bin"})
        )
        self.enterContext(
            patch.object(
                os, "pidfd_open", create=True, side_effect=lambda pid: os.open(os.devnull, 0)
            )
        )
        self.signal = self.enterContext(
            patch.object(sandbox.signal, "pidfd_send_signal", create=True)
        )
        self.enterContext(patch.object(sandbox, "_feed", side_effect=lambda fd, stop: os.close(fd)))
        self.ipc = self.root / "ipc"
        self.ipc.mkdir()
        for device in ("fb.shm", "audio.shm"):
            path = self.ipc / device
            path.write_bytes(device.encode())
            path.chmod(0o644)
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(str(self.ipc / "input.sock"))
        self.addCleanup(self.box.close)

    def test_standalone_python_keeps_pidfd_semantics(self):
        with (
            patch.object(sandbox, "os", Mock(spec=[])),
            patch.object(sandbox, "signal", Mock(spec=[])),
            patch.object(sandbox, "_pidfd_syscall", return_value=27) as syscall,
        ):
            handle = sandbox._pidfd_open(123)
            syscall.assert_called_once_with(434, 123, 0)
            sandbox._pidfd_signal(handle, 0)
            syscall.assert_called_with(424, 27, 0, None, 0)
            syscall.side_effect = ProcessLookupError()
            with self.assertRaises(ProcessLookupError):
                sandbox._pidfd_signal(handle, 9)

    def test_stage_needs_no_world_and_is_reused(self):
        self.ipc.rename(self.root / "later")
        self.box.stage()
        self.assertFalse(self.box.workspace.exists())
        with self.assertRaises(RuntimeError):
            _ = self.box.command
        (self.root / "later").rename(self.ipc)
        self.box.prepare()
        self.stage.assert_called_once()

    def test_stage_failure_leaves_existing_workspace_intact(self):
        self.box.workspace.mkdir()
        (self.box.workspace / "before").write_text("ok")
        self.stage.side_effect = OSError("missing toolchain")
        with self.assertRaises(OSError):
            self.box.stage()
        self.box.close()
        self.assertEqual((self.box.workspace / "before").read_text(), "ok")
        self.assertFalse(list(self.root.glob(".offline-*")))

    def test_restore_run_and_idempotent_close(self):
        saved = self.box.workspace
        saved.mkdir()
        (saved / "before").write_text("a")
        self.box.prepare()
        jail = self.box.jail
        self.assertFalse(saved.exists())
        self.assertEqual((self.box.workspace / "before").read_text(), "a")
        (self.box.workspace / "after").write_text("b")
        self.assertTrue(self.box.tmp.is_dir())
        self.assertTrue((jail / "dev/urandom").is_fifo())
        devices = jail / "run/gethere/ipc"
        self.assertFalse((devices / "input.sock").exists())
        for name in ("fb.shm", "audio.shm"):
            self.assertTrue((devices / name).samefile(self.ipc / name))
            self.assertEqual((devices / name).stat().st_mode & 0o777, 0o644)
        self.assertIn("-ISB", self.box.command)
        self.assertEqual(json.loads(self.box.command[-1]), {"PATH": "/usr/bin"})
        self.box.close()
        self.box.close()
        self.assertFalse(jail.exists())
        self.assertEqual((saved / "after").read_text(), "b")
        self.assertEqual((self.ipc / "audio.shm").stat().st_nlink, 1)
        with self.assertRaises(RuntimeError):
            _ = self.box.command

    def test_refuse_unsafe_restore_without_changing_link_target(self):
        self.box.workspace.mkdir()
        link = self.box.workspace / "x"
        link.symlink_to(self.ipc / "fb.shm")
        with self.assertRaises(ValueError):
            self.box.prepare()
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_bytes(), b"fb.shm")
        self.assertFalse(list(self.root.glob(".offline-*")))

    def test_writable_ipc_fails_closed_without_chmod(self):
        device = self.ipc / "audio.shm"
        device.chmod(0o666)
        with self.assertRaises(ValueError):
            self.box.prepare()
        self.assertEqual(device.stat().st_mode & 0o777, 0o666)
        self.assertEqual((self.ipc / "fb.shm").stat().st_nlink, 1)
        self.assertFalse(list(self.root.glob(".offline-*")))

    def test_no_kill_if_uid_busy_or_pid_owner_changed(self):
        with self.assertRaises(ValueError):
            sandbox.drain(0)
        with (
            patch.object(sandbox, "processes", return_value=iter([42])),
            self.assertRaisesRegex(RuntimeError, "busy"),
        ):
            self.box.prepare()
        with (
            patch.object(sandbox, "processes", side_effect=[[42], []]),
            patch.object(sandbox, "_owned", return_value=False),
        ):
            sandbox.drain(self.box.uid)
        self.signal.assert_not_called()

    def test_stop_quiesces_writers_before_the_final_scan(self):
        self.box.prepare()
        workspace = self.box.workspace
        (workspace / "program.py").write_text("print(1)")
        with patch.object(sandbox, "drain") as drain:
            self.box.stop()
            self.assertTrue((workspace / "program.py").exists())
            with self.assertRaises(RuntimeError):
                _ = self.box.command
            self.box.close()
            drain.assert_called_once_with(self.box.uid)
        self.assertNotEqual(self.box.workspace, workspace)
        self.assertEqual((self.box.workspace / "program.py").read_text(), "print(1)")

    def test_close_retains_workspace_if_process_cleanup_requires_retry(self):
        self.box.prepare()
        (self.box.workspace / "script").write_text("ok")
        with (
            patch.object(sandbox, "drain", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.box.close()
        self.assertEqual((self.box.workspace / "script").read_text(), "ok")
        self.box.close()
        self.assertEqual((self.box.workspace / "script").read_text(), "ok")

    def test_failed_preflight_is_fatal(self):
        self.box.prepare()
        result = subprocess.CompletedProcess([], 0, '{"ok":false,"checks":{"network":false}}', "")
        with (
            patch.object(subprocess, "run", return_value=result) as run,
            self.assertRaisesRegex(RuntimeError, "network"),
        ):
            self.box.check()
        self.assertIn("/usr/bin/timeout", run.call_args.args[0])
        self.assertNotIn("preexec_fn", run.call_args.kwargs)

    def test_missing_filter_library_is_fatal(self):
        with (
            patch.object(policy.C, "CDLL", side_effect=OSError("missing")),
            self.assertRaisesRegex(OSError, "missing"),
        ):
            policy._filter()


if __name__ == "__main__":
    unittest.main()
