"""Exercise the shared console socket without Docker, credentials or a game."""

import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gethere.adapters.mcp_stdio import call
from gethere.bridge import OUTPUT_LIMIT, Bridge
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
