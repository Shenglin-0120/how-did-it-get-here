import os
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import provenance as trace
from gethere.evidence import digest


class TestSandboxTmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.workspace, self.scratch = self.base / "workspace", self.base / "tmp"
        self.workspace.mkdir()
        self.scratch.mkdir()
        self.w = trace.Workspace(self.workspace, self.base, Mock(), sandbox_pid=123)

    def pin(self):
        # Resolve only the sandbox's root through this fixture. All following opens use real fds.
        original = os.open

        def fixture(path, *args, **kwargs):
            return original(self.base if path == "/proc/123/root" else path, *args, **kwargs)

        with patch.object(os, "open", fixture):
            self.w.tmp_fd = trace._sandbox_tmp(self.workspace, 123)
            with self.assertRaisesRegex(ValueError, "Unexpected sandbox workspace"):
                trace._sandbox_tmp(self.base, 123)
        self.addCleanup(self.w.stop)
        self.w.watches[1] = trace.TMP

    def test_pinned_tmp_and_workspace_paths_do_not_collide(self):
        self.pin()
        (self.workspace / "m").write_text("workspace")
        (self.workspace / "v.png").write_bytes(b"workspace image")
        (self.scratch / "m").write_text("tmp")
        (self.scratch / "v.png").write_bytes(b"temporary image")
        (self.scratch / ".cache").mkdir()
        (self.scratch / ".cache" / "index").write_text("cache")
        (self.scratch / "tools").mkdir()
        (self.scratch / "tools" / "run.py").write_text("print(1)")
        self.scratch.rename(self.base / "detached")
        self.scratch.mkdir()
        (self.scratch / "other").write_text("unrelated sandbox")
        info = self.w.stop()
        self.assertEqual(info["gaps"], 0)
        self.assertEqual(info["tmp_files"], 2)
        self.assertEqual(set(map(str, self.w.versions)), {"m", "v.png", "/tmp/m", "/tmp/tools/run.py"})
        self.assertNotEqual(self.w.versions[Path("m")], self.w.versions[Path("/tmp/m")])
        self.assertIsNone(self.w.tmp_fd)

    def test_extensionless_revisions_and_deletion(self):
        self.pin()
        f = self.scratch / "m"

        def event(name, mask):
            data = name.encode() + b"\0"
            self.w._drain(struct.pack("iIII", 1, mask, 0, len(data)) + data)

        f.write_text("print(1)")
        f.chmod(0o700)
        event("m", trace.CLOSE_WRITE)
        first = digest(f)
        f.write_text("print(22)")
        event("m", trace.CLOSE_WRITE)
        second = digest(f)
        f.unlink()
        event("m", trace.DELETE)
        event("ignored.PNG", trace.CLOSE_WRITE)
        self.w._flush_missing()
        self.assertEqual(self.w.errors, 0)
        self.assertNotIn(Path("/tmp/m"), self.w.versions)
        self.assertEqual((self.w.blobs / first).read_text(), "print(1)")
        self.assertEqual((self.w.blobs / second).read_text(), "print(22)")
        a, b, c = self.w.j.emit.call_args_list
        self.assertTrue(a.kwargs["executable"])
        self.assertEqual(b.kwargs["previous"], first)
        self.assertEqual(c.args, ("file_unlink",))
        self.assertEqual((c.kwargs["path"], c.kwargs["previous"]), ("/tmp/m", second))

    def test_tmp_escapes_are_never_read(self):
        self.pin()
        secret = self.base / "outside"
        secret.write_text("private")
        (self.scratch / "redirect").symlink_to(self.base)
        for rel in ["/tmp/redirect/outside", "/tmp/../outside", str(secret)]:
            with self.assertRaises((OSError, ValueError)):
                self.w._open(Path(rel))
        self.assertFalse(self.w.versions)

    @unittest.skipUnless(sys.platform == "linux", "requires inotify")
    def test_live_tmp_watch(self):
        captured = threading.Event()
        self.w.j.emit.side_effect = lambda k, **kw: captured.set() if k == "file_version" else None
        with patch.object(trace, "_sandbox_tmp", return_value=os.open(self.scratch, trace.DIRECTORY)):
            self.w.start()
        try:
            (self.scratch / "m").write_text("print('sandbox')")
            self.assertTrue(captured.wait(3))
            self.assertEqual(self.w.versions[Path("/tmp/m")], digest(self.scratch / "m"))
        finally:
            self.w.stop()
