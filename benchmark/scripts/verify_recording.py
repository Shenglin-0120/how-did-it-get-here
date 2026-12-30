#!/usr/bin/env python3
"""Exercise the entire recording path against synthetic IPC, never a real trial.

Example on the evaluation host:
  python3 -B scripts/verify_recording.py --codec av1_nvenc --streams 5 --seconds 12.2

Each source alternates black and white, with a constant stereo test signal.
All media and shared buffers stay in private temporary directories. The JSON
report on stdout separates encoder success, source losses and CFR resampling.
This is a transport test, not a measurement of scene quality or game load.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gethere.recording import Recorder, _now, probe_codec
from tests.test_recording import Synthetic


def trial(params: tuple) -> dict:
    index, count, seconds, codec = params
    with tempfile.TemporaryDirectory(prefix="gethere-synthetic-") as folder:
        root = Path(folder)
        out = root / "recording"
        source = Synthetic(root, 1280, 720)
        start = _now()
        rec = Recorder(root, out, start, codec=codec, segment_s=2)
        rec.start()
        try:
            source.run(start, seconds)
            end = _now()
            # Complete the last 20 ms stereo chunk before the input disappears.
            time.sleep(0.023)
            source.update(start, skip=True)
        finally:
            info = rec.stop(end_ns=locals().get("end"))
            source.close()
        info.update(stream=index, streams=count, published=source.seq)
        if not info["ok"]:
            if (out / "ffmpeg.log").is_file():
                info["ffmpeg_tail"] = (out / "ffmpeg.log").read_text()[-600:]
            return info
        with (out / "frames.csv").open() as fp:
            frames = list(csv.DictReader(fp))
        media_frames = 0
        for line in (out / "index.jsonl").read_text().splitlines():
            item = json.loads(line)
            part = out / item["file"]
            if hashlib.sha256(part.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError("digest check failed")
            media_frames += item["frame_count"]
        info["index_verified"] = media_frames == len(frames) == info["frames"] and all(
            int(r["index"]) == i for i, r in enumerate(frames)
        )
        info["unaccounted_source_frames"] = (
            source.seq - info["captured_frames"] - info["dropped_frames"]
        )
        return info


def main() -> int:
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--codec", choices=("libx264", "av1_nvenc"), help="default: probe as in DEV42")
    opts.add_argument("--streams", type=int, choices=range(1, 6), default=1)
    opts.add_argument("--seconds", type=float, default=3.5)
    args = opts.parse_args()
    if not (1.0 <= args.seconds <= 600):
        opts.error("--seconds must be between 1 and 600")
    codec = args.codec or probe_codec()
    jobs = [(slot + 1, args.streams, args.seconds, codec) for slot in range(args.streams)]
    with multiprocessing.get_context("spawn").Pool(args.streams) as pool:
        results = pool.map(trial, jobs)
    print(json.dumps(dict(synthetic=True, results=results), indent=2))
    return int(
        any(
            not r["ok"]
            or not r["index_verified"]
            or r["dropped_frames"]
            or r["unaccounted_source_frames"]
            for r in results
        )
    )


if __name__ == "__main__":
    sys.exit(main())
