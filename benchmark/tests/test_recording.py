"""Offline IPC fixtures. No model, game, network or production world is used."""

import csv
import hashlib
import json
import mmap
import os
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from gethere.recording import DEFAULT_RECORDING, Recorder, _now, _pcm


class Synthetic:
    """Clocked BGRA frame and stereo sample producers with v1 device headers."""

    def __init__(self, root, w=128, h=96):
        self.stride = w * h * 4
        self.fb = self.map(root / "fb.shm", 128 + 4 * self.stride)
        self.audio = self.map(root / "audio.shm", 128 + 240000 * 4)
        struct.pack_into("<8I", self.fb, 0, 0x47484642, 1, w, h, w * 4, 4, 1, 2)
        struct.pack_into("<6I", self.audio, 0, 0x47484155, 1, 48000, 2, 1, 240000)
        self.audio[128:] = struct.pack("<2h", 128, -128) * 240000
        self.seq = 0
        self.black = bytes(self.stride)
        self.white = b"\xff" * self.stride

    @staticmethod
    def map(path, count):
        with path.open("w+b") as f:
            f.truncate(count)
            return mmap.mmap(f.fileno(), count)

    def update(self, start, skip=False):
        now = _now()
        if not skip:
            self.seq += 1
            pos = (self.seq - 1) % 4
            first = 128 + pos * self.stride
            self.fb[first : first + self.stride] = self.white if self.seq % 2 else self.black
            ts = _now()
            struct.pack_into("<Q", self.fb, 96 + pos * 8, ts)
            struct.pack_into("<5Q", self.fb, 32, self.seq, pos, self.seq, 0, ts)
        samples = int((now - start) * 48000 / 1e9) // 960 * 960
        struct.pack_into("<3Q", self.audio, 32, samples, start + samples * 10**9 // 48000, 0)

    def run(self, start, seconds, skip=False):
        index = 0
        while _now() - start < seconds * 1e9:
            if skip and index == 20:
                self.seq += 3
            self.update(start, skip and 22 <= index < 36)
            index += 1
            time.sleep(max(0, (start + index * 10**9 // 60 - _now()) / 1e9))

    def close(self):
        self.fb.close()
        self.audio.close()


class TestRecording(unittest.TestCase):
    def test_default_archive_settings(self):
        rec = Recorder(Path("."), Path("rec"), 1)
        rec._width, rec._height = 1280, 720
        cmd = rec._command(4)
        self.assertEqual(rec.profile, DEFAULT_RECORDING)
        for flag, value in {
            "-c:v": "av1_nvenc",
            "-framerate": "30",
            "-rc": "vbr",
            "-cq": "36",
            "-b:v": "0",
            "-preset": "p4",
            "-maxrate": "2M",
            "-bufsize": "4M",
            "-g": "60",
            "-segment_time": "300",
            "-c:a": "libopus",
            "-b:a": "96k",
        }.items():
            self.assertEqual(cmd.count(flag), 1)
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        self.assertNotIn("cbr", cmd)

    def test_missing_source_reports_error(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            recorder = Recorder(Path(d), out, _now())
            recorder.start()
            result = recorder.stop()
            self.assertFalse(result["ok"])
            self.assertFalse(result["running"])
            self.assertIn("fb.shm", result["errors"][0])
            with self.assertRaises(FileExistsError):
                Recorder(Path(d), out, _now()).start()

    def test_recovery_with_and_without_tail(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = Synthetic(root)
            self.addCleanup(src.close)
            start = _now()
            for _ in range(3):
                src.update(start)
            for legacy, expected in [(False, 3), (True, 1)]:
                rec = Recorder(root, root / "rec", start)
                rec._width, rec._height, rec._slots = 128, 96, 4
                if legacy:
                    src.fb[96:128] = bytes(32)
                # Stop the synchronous test poller once it has seen seq=3.
                from unittest.mock import patch

                with patch.object(rec._stopping, "is_set", side_effect=[False, True]):
                    rec._poll(src.fb, None)
                self.assertEqual(rec._frames.qsize(), expected)
                self.assertEqual(rec.status()["recovered_frames"], expected - 1)
                seqs = [rec._frames.get()[0] for _ in range(expected)]
                self.assertEqual(seqs, list(range(4 - expected, 4)))

    def test_audio_ring_wrap(self):
        ring = 240000
        buf = bytes(128) + b"".join(struct.pack("<i", i) for i in range(ring))
        result, count = _pcm(buf, ring, ring + 3, ring - 2, 6)
        self.assertEqual(struct.unpack("<6i", result), (ring - 2, ring - 1, 0, 1, 2, 0))
        self.assertEqual(count, 1)
        self.assertEqual(_pcm(buf, ring, ring + 2000, 0, 30), (bytes(120), 30))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_segmented_offline_recording(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out = root / "rec"
            codec = os.environ.get("GH_TEST_CODEC", "libx264")
            src = Synthetic(root, 1280, 720) if codec.endswith("_nvenc") else Synthetic(root)
            self.addCleanup(src.close)
            start = _now()
            rec = Recorder(root, out, start, segment_s=1, offset_ms=42000, codec=codec)
            rec.start()
            try:
                src.run(start, 2.35, skip=True)
            finally:
                status = rec.stop()
            self.assertTrue(status["ok"], (status, (out / "ffmpeg.log").read_text()))
            metadata = json.loads((out / "metadata.json").read_text())
            self.assertEqual(status["fps"], 30)
            self.assertGreater(status["resampled_out"], 0)
            for k, v in rec.profile.items():
                self.assertEqual(metadata[k], v)
                self.assertEqual(status[k], v)
            self.assertGreaterEqual(status["source_seq_gaps"], 3)
            self.assertGreater(status["duplicated_frames"], 1)
            self.assertLessEqual(status["audio_missing_samples"], 2500)
            self.assertEqual(status["segments"], 3)
            self.assertFalse(status["running"])
            index = [json.loads(s) for s in (out / "index.jsonl").read_text().splitlines()]
            n = 0
            for item in index:
                path = out / item["file"]
                self.assertEqual(item["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
                result = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-count_packets",
                            "-show_streams",
                            "-of",
                            "json",
                            str(path),
                        ]
                    )
                )
                video, audio = result["streams"]
                self.assertEqual(video["codec_type"], "video")
                self.assertEqual(video["r_frame_rate"], "30/1")
                if codec == "av1_nvenc":
                    self.assertEqual(video["codec_name"], "av1")
                    self.assertEqual(metadata["cq"], 36)
                self.assertEqual(audio["codec_name"], "opus")
                self.assertEqual(int(video["nb_read_packets"]), item["frame_count"])
                self.assertEqual(item["first_frame"], n)
                n += item["frame_count"]
            with (out / "frames.csv").open() as fp:
                frames = list(csv.DictReader(fp))
            self.assertEqual(n, len(frames))
            self.assertEqual(n, status["frames"])
            self.assertEqual(frames[0]["match_ns"], "42000000000")
            self.assertTrue(any(x["kind"] == "repeat" for x in frames))
            self.assertTrue(all(int(x["index"]) == i for i, x in enumerate(frames)))
            self.assertTrue(
                all(int(x["source_host_ns"]) >= start or x["kind"] == "blank" for x in frames)
            )
            self.assertTrue(all(int(x["segment"]) == i // 30 for i, x in enumerate(frames)))
            self.assertLess(abs(n / 30 - status["audio_samples"] / 48000), 0.04)
            self.assertEqual(status, rec.stop())


if __name__ == "__main__":
    unittest.main()
