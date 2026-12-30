"""Exercise the shared console socket without Docker, credentials or a game."""

import hashlib
import json
import struct
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from gethere.adapters.mcp_stdio import call, tools
from gethere.bridge import COMMAND_LIMIT, OUTPUT_LIMIT, Bridge
from gethere.evidence import Journal
from gethere.match_clock import mono_ns


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.socket = self.root / "io.sock"
        journal = Journal(self.root / "events.jsonl", mono_ns())
        self.addCleanup(journal.close)
        self.bridge = Bridge(
            self.socket, "fixture", mono_ns() + 10**10, self.root / "console.jsonl", journal
        )
        self.addCleanup(lambda: self.socket.exists() and self.bridge.close())

    def check_text(self, i, reply, truncated=False):
        data = reply["content"][0]["text"].encode()
        path = self.bridge.archive / f"{i:05}.txt"
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        row = json.loads(self.bridge.log.read_text().splitlines()[i - 1])
        self.assertEqual(row["i"], i)
        self.assertEqual(row["text_bytes"], len(data))
        self.assertEqual(row["text_sha256"], hashlib.sha256(data).hexdigest())
        self.assertIs(row["text_truncated"], truncated)
        for log in self.root.glob("*.jsonl"):
            self.assertNotIn("private", log.read_text())
        return row

    def test_console_archives_exact_visible_text_and_image(self):
        png = b"\x89PNG\r\n\x1a\nfixture"
        frame = struct.pack("<QQ", 44, 55) + png
        cmd = "private-ocr"
        output = "private 位置 1,2,3".encode() + b"\xff\n"
        with patch.object(self.bridge, "execute", side_effect=[(1, output), (0, frame), (0, frame)]):
            result = call({"command": cmd, "screen": True}, self.socket)
            screen = call({}, self.socket)
        self.assertIn("exit 1\nprivate 位置 1,2,3\ufffd\n", result["content"][0]["text"])
        row = self.check_text(1, result)
        self.assertEqual((self.bridge.archive / "00001.sh").read_text(), cmd)
        self.assertEqual((self.bridge.archive / "00001.png").read_bytes(), png)
        self.assertEqual(row["png_sha256"], hashlib.sha256(png).hexdigest())
        self.assertEqual(self.check_text(2, screen)["frame_seq"], 44)
        self.assertFalse((self.bridge.archive / "00002.sh").exists())

    def test_command_timeout_uses_remaining_budget_or_shorter_request(self):
        timeout = tools[0]["inputSchema"]["properties"]["timeout_s"]
        self.assertNotIn("maximum", timeout)
        self.bridge.deadline = mono_ns() + 300 * 10**9
        with patch.object(self.bridge, "execute", return_value=(0, b"")) as execute:
            for args in ({}, {"timeout_s": 180}, {"timeout_s": 500}):
                call({"command": "run", **args}, self.socket, deadline_ns=self.bridge.deadline)
                argv, seconds, _ = execute.call_args.args
                self.assertAlmostEqual(float(argv[3]), seconds)
                self.assertAlmostEqual(seconds, min(args.get("timeout_s", 300), 300), delta=2)
            for bad in (0, -1, 1.5, True, None, "60"):
                self.assertTrue(call({"command": "run", "timeout_s": bad}, self.socket)["isError"])
            self.assertEqual(execute.call_count, 3)

    def test_command_limit_is_in_bytes_before_json_escaping(self):
        cmd = "界" + "\n" * (COMMAND_LIMIT - 3)
        with patch.object(self.bridge, "execute", return_value=(0, b"")) as execute:
            call({"command": cmd}, self.socket)
            self.assertEqual(execute.call_args.args[0][-1], cmd)
            for bad in (cmd + "a", "echo\0x"):
                self.assertTrue(call({"command": bad}, self.socket)["isError"])
            self.assertEqual(execute.call_count, 1)

    def test_truncation_drains_both_streams_and_preserves_exit_code(self):
        # A local fixture replaces docker exec. The model command stays inert argv.
        for i, status in enumerate((0, 7), 1):
            self.bridge.cmd = [
                sys.executable,
                "-I",
                "-B",
                "-c",
                (
                    f"import sys; sys.stdout.buffer.write(b'x' * {OUTPUT_LIMIT}); sys.stdout.flush(); "
                    f"sys.stderr.buffer.write(b'y' * 1000000); sys.exit({status})"
                ),
            ]
            result = call({"command": "fixture"}, self.socket)
            self.assertEqual(self.check_text(i, result, True)["exit"], status)
            expected = "x" * OUTPUT_LIMIT + "\n[truncated at output limit]"
            self.assertTrue(result["content"][0]["text"].endswith(expected))

    def test_early_stop_releases_a_silent_command(self):
        started = self.root / "started"
        self.bridge.cmd = [
            sys.executable,
            "-I",
            "-B",
            "-c",
            "import pathlib, sys, time; pathlib.Path(sys.argv[1]).touch(); time.sleep(8)",
            str(started),
        ]
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(call, {"command": "fixture"}, self.socket)
            limit = time.monotonic() + 2
            while not started.exists() and time.monotonic() < limit:
                time.sleep(0.01)
            self.assertTrue(started.exists())
            self.bridge.closed = True
            self.assertTrue(pending.result(timeout=2)["isError"])
            self.bridge.close()

    def test_deadline_cancels_even_without_output(self):
        self.bridge.cmd = [sys.executable, "-I", "-B", "-c", "import time; time.sleep(8)"]
        self.bridge.deadline = mono_ns() + 200_000_000
        reply = call({"command": "fixture"}, self.socket, deadline_ns=self.bridge.deadline)
        self.assertTrue(reply["isError"])
        self.assertIn("TimeoutError", reply["content"][0]["text"])
        row = self.check_text(1, reply)
        self.assertIsNone(row["exit"])
        self.assertEqual(row["error"], "TimeoutError")
        self.assertLess(mono_ns() - self.bridge.deadline, 2 * 10**9)

    def test_truncation_image_error_and_sanitized_exception(self):
        long_output = b"x" * OUTPUT_LIMIT + b"\n[truncated at output limit]"
        results = [(1, long_output), (1, b"private" * 50), OSError("private")]
        with patch.object(self.bridge, "execute", side_effect=results):
            self.check_text(1, call({"command": "long"}, self.socket), truncated=True)
            image = call({}, self.socket)
            self.assertIn("Image error: private", image["content"][0]["text"])
            self.check_text(2, image, truncated=True)
            failure = call({"command": "bad"}, self.socket)
            self.assertTrue(failure["isError"])
            self.assertEqual(failure["content"][0]["text"], "Console error: OSError")
            self.check_text(3, failure)

    def test_archive_failure_is_visible_and_preserves_original(self):
        path = self.bridge.archive / "00001.txt"
        path.write_text("old")
        with patch.object(self.bridge, "execute", return_value=(0, b"private")):
            reply = call({"command": "echo"}, self.socket)
        self.assertIn("private", reply["content"][0]["text"])
        self.assertEqual(path.read_text(), "old")
        self.assertIn("observation_archive_error", (self.root / "events.jsonl").read_text())
        self.assertIsNone(json.loads(self.bridge.log.read_text())["text_sha256"])
        with self.assertRaisesRegex(OSError, "archive"):
            self.bridge.close()
