"""Host-only event journal. Primary time is CLOCK_MONOTONIC_RAW in nanoseconds."""

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path

from .match_clock import mono_ns


def atomic(path, obj):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


class Journal:
    def __init__(self, path, start_ns, offset_ms=0):
        self.path = Path(path)
        self.f = self.path.open("x", buffering=1)
        self.lock = threading.Lock()
        self.seq = 0
        self.start_ns = start_ns
        self.offset_ms = offset_ms
        self.current_call = None

    def emit(self, kind, *, ns=None, **fields):
        ns = mono_ns() if ns is None else ns
        with self.lock:
            self.seq += 1
            event = dict(
                fields,
                seq=self.seq,
                kind=kind,
                host_mono_ns=ns,
                elapsed_ns=ns - self.start_ns + self.offset_ms * 1_000_000,
            )
            self.f.write(json.dumps(event, separators=(",", ":")) + "\n")
        return event

    def close(self):
        with self.lock:
            if not self.f.closed:
                self.f.flush()
                os.fsync(self.f.fileno())
                self.f.close()


def timeline(run, start_ns, offset_ms):
    """External merge using sqlite keeps RAM bounded for multi-hour runs."""
    run = Path(run)
    tel = run / "world_state" / "telemetry"
    driver = run / "driver"
    origin = start_ns - offset_ms * 1_000_000
    tmp = driver / "timeline.sqlite.tmp"
    counts = {}
    db = sqlite3.connect(tmp)
    try:
        db.execute("DROP TABLE IF EXISTS events")
        db.execute("CREATE TABLE events(elapsed_ns INTEGER, kind TEXT, record TEXT)")
        for name, path in [
            ("runtime", driver / "events.jsonl"),
            ("input", tel / "input_audit.jsonl"),
            ("lifecycle", tel / "lifecycle.jsonl"),
            ("capture", tel / "capture_perf.jsonl"),
            ("audio", tel / "audio_perf.jsonl"),
            ("server_overload", tel / "server_overload.jsonl"),
            ("advancement_observed", tel / "advancements_timeline.jsonl"),
        ]:
            counts[name] = 0
            if not path.exists():
                continue
            with path.open() as f:
                for line in f:
                    try:
                        row = json.loads(line)
                        ns = row.get("ts_ns", row.get("host_mono_ns"))
                        if ns is None:
                            raise ValueError("Missing source timestamp")
                        if name == "advancement_observed" and row.get("source") == "authoritative_save":
                            row["time_basis"] = "save_discovery"
                        if name == "capture" and "wall_ms" in row:
                            row["capture_clock_ms"] = row.pop("wall_ms")
                        row.update(elapsed_ns=ns - origin)
                        if name != "runtime":
                            row["stream"] = name
                        db.execute(
                            "INSERT INTO events VALUES(?,?,?)",
                            (ns - origin, name, json.dumps(row, separators=(",", ":"))),
                        )
                        counts[name] += 1
                    except (ValueError, TypeError, KeyError):
                        counts["malformed"] = counts.get("malformed", 0) + 1
        summary = tel / "judge_summary.json"
        if summary.exists():
            for key, e in json.loads(summary.read_bytes()).get("verified_advancements", {}).items():
                ns = (e["wall_ms"] + offset_ms) * 1_000_000
                if e.get("source") == "realtime_log" and e.get("host_mono_ns"):
                    ns = e["host_mono_ns"] - origin
                entry = dict(
                    kind="advancement_verified",
                    id=key,
                    elapsed_ns=ns,
                    time_basis="log_received"
                    if e.get("source") == "realtime_log"
                    else "save_utc_second",
                    source_record=e,
                )
                db.execute("INSERT INTO events VALUES(?,?,?)", (ns, "verified", json.dumps(entry)))
        with (driver / "timeline.jsonl.tmp").open("w") as out:
            for (record,) in db.execute("SELECT record FROM events ORDER BY elapsed_ns, rowid"):
                out.write(record + "\n")
        (driver / "timeline.jsonl.tmp").replace(driver / "timeline.jsonl")
    finally:
        db.close()
        tmp.unlink(missing_ok=True)
    return counts


def inspect_time(run, at_ms):
    """Locate a cumulative match time in the video, event log and observed code history."""
    import csv

    run = Path(run)
    status = json.loads((run / "status.json").read_bytes())
    if not status["offset_ms"] <= at_ms < status["elapsed_ms"]:
        raise ValueError("Time is outside this segment. Use its cumulative half-open time range.")
    rec = run / "recording"
    config = json.loads((rec / "metadata.json").read_bytes())
    target = at_ms * 1000000
    frame = None
    with (rec / "frames.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            if int(row["match_ns"]) > target:
                break
            frame = row
    if not frame:
        raise ValueError("Missing frame mapping")
    segment = int(frame["segment"])
    with (rec / "index.jsonl").open() as f:
        part = next(p for i, p in enumerate(map(json.loads, f)) if i == segment)
    if int(frame["index"]) >= part["first_frame"] + part["frame_count"]:
        raise ValueError("Missing recorded frame")
    latest = {}
    for row in iter_timeline_before(run / "driver/timeline.jsonl", target):
        kind = row.get("kind")
        if kind in (
            "call_start",
            "call_end",
            "file_version",
            "health",
            "advancement_verified",
            "trace_gap",
        ):
            latest[kind] = row
        if kind == "process_observed" and row.get("workspace_arguments"):
            latest["process_with_file_argument"] = row
        if row.get("stream") == "input":
            latest["input"] = row
    media_pts = (int(frame["index"]) - part["first_frame"]) / config["fps"] + float(
        part.get("video_first_pts_s") or 0
    )
    return dict(
        at_ms=at_ms,
        attempt_id=status["attempt_id"],
        video=str(rec / part["file"]),
        seek_seconds=round(media_pts, 6),
        frame=frame,
        latest_observations=latest,
    )


def iter_timeline_before(file, target):
    with file.open() as stream:
        for row in map(json.loads, stream):
            if row["elapsed_ns"] > target:
                break
            yield row
