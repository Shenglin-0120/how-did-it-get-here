"""Host-only, bounded A/V recording of the GetHere v1 read-only IPC buffers.

The video and audio CSVs are the source of truth for timing. A video frame's PTS
is its output index divided by fps, not necessarily the device acquisition time.
Reused frames and unavailable samples remain explicit. No reads or writes go
through an agent, and the producer never waits for a recorder.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import json
import mmap
import os
import queue
import re
import struct
import subprocess as sp
import threading
import time
from pathlib import Path

_NS = 1_000_000_000
_RATE = 48_000
_HEADER = 128
_CHUNK = 960

# Both archive profiles have the same peak disk budget. The game keeps its own clock.
_ARCHIVE = dict(fps=30, segment_s=300, maxrate="2M", bufsize="4M")
DEFAULT_RECORDING = dict(_ARCHIVE, codec="av1_nvenc", rate_control="vbr", cq=36)
_CPU_RECORDING = dict(_ARCHIVE, codec="libx264", bitrate="1800k", preset="veryfast", threads=2)
# Allow for peak video + 96 kb/s stereo and mux/timing overhead, not average VBR.
RECORDING_BYTES_PER_SECOND = 300_000


def recording_profile(codec: str) -> dict:
    for profile in (DEFAULT_RECORDING, _CPU_RECORDING):
        if profile["codec"] == codec:
            return profile.copy()
    raise ValueError("Unsupported archive profile")


def _video_args(profile: dict) -> list[str]:
    args = [
        "-c:v", profile["codec"],
        "-g", str(profile["fps"] * min(profile["segment_s"], 2)),
        "-bf", "0",
        "-force_key_frames", f"expr:gte(t,n_forced*{profile['segment_s']})",
        "-b:v", profile.get("bitrate", "0"),
    ]
    if "maxrate" in profile:
        args += ["-maxrate", profile["maxrate"], "-bufsize", profile["bufsize"]]
    if profile["codec"] == "libx264":
        return args + [
            "-preset", profile["preset"], "-threads", str(profile["threads"]), "-pix_fmt", "yuv420p"
        ]
    args += ["-rc", profile.get("rate_control", "cbr")]
    if "cq" in profile:
        args += ["-cq", str(profile["cq"])]
    return args + ["-preset", "p4", "-tune", "hq", "-forced-idr", "1"]


def probe_codec() -> str:
    """Open a real encoder before launching DEV42. Never switch during a trial."""
    failures = []
    for profile in (DEFAULT_RECORDING, _CPU_RECORDING):
        cmd = [
            "ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1",
            "-f", "rawvideo", "-video_size", "1280x720", "-pixel_format", "bgra",
            "-framerate", str(profile["fps"]), "-i", "pipe:0",
            *_video_args(profile), "-f", "null", "-",
        ]
        try:
            sp.run(cmd, input=bytes(1280 * 720 * 4), stderr=sp.PIPE, check=True, timeout=10)
            return profile["codec"]
        except (sp.CalledProcessError, sp.TimeoutExpired) as exc:
            error = (exc.stderr or b"").decode(errors="replace").strip()
            failures.append(f"{profile['codec']}: {error[:200] or type(exc).__name__}")
    raise RuntimeError("No working recording encoder. " + " / ".join(failures))


def _now() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def _map(path: Path) -> mmap.mmap:
    with path.open("rb") as stream:
        return mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ)


def _json(path: Path, data: dict) -> None:
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _write(fd: int, data: bytes) -> None:
    buf = memoryview(data)
    while buf:
        n = os.write(fd, buf)
        if n <= 0:
            raise BrokenPipeError("ffmpeg input closed")
        buf = buf[n:]


def _pcm(audio: mmap.mmap, ring: int, total: int, first: int, count: int) -> tuple[bytes, int]:
    """Read an absolute interval of stereo S16LE, padding missing ranges only."""
    lo, hi = max(first, 0, total - ring + _CHUNK), min(first + count, total)
    if lo >= hi:
        return bytes(count * 4), count
    i = lo % ring
    n = min(hi - lo, ring - i)
    data = audio[_HEADER + i * 4 : _HEADER + (i + n) * 4]
    data += audio[_HEADER : _HEADER + (hi - lo - n) * 4]
    return (bytes((lo - first) * 4) + data + bytes((first + count - hi) * 4), count - (hi - lo))


class Recorder:
    """One recording per attempt. Use a fresh output directory for every segment of a trial."""

    def __init__(
        self,
        ipc_dir: Path,
        output_dir: Path,
        start_ns: int,
        *,
        fps: int = DEFAULT_RECORDING["fps"],
        codec: str = DEFAULT_RECORDING["codec"],
        bitrate: str | None = None,
        segment_s: int = DEFAULT_RECORDING["segment_s"],
        offset_ms: int = 0,
    ):
        if not (
            1 <= fps <= 120 and isinstance(fps, int) and isinstance(segment_s, int) and segment_s >= 1
        ):
            raise ValueError("invalid frame rate or segment duration")
        if codec not in ("av1_nvenc", "h264_nvenc", "hevc_nvenc", "libx264"):
            raise ValueError("unsupported recording codec")
        if bitrate is not None and not re.fullmatch(r"[1-9]\d*(?:\.\d+)?[kKM]?", bitrate):
            raise ValueError("invalid video bitrate")
        if start_ns <= 0 or offset_ms < 0:
            raise ValueError("invalid monotonic anchor or offset")
        self.ipc, self.out = Path(ipc_dir), Path(output_dir)
        self.start_ns, self.offset_ms = int(start_ns), int(offset_ms)
        self.fps, self.codec, self.segment_s = fps, codec, segment_s
        if codec in ("av1_nvenc", "libx264") and bitrate is None:
            self.profile = recording_profile(codec)
            self.profile.update(fps=fps, segment_s=segment_s)
        else:
            # Explicit diagnostic overrides do not affect the benchmark profiles.
            self.profile = dict(codec=codec, fps=fps, segment_s=segment_s, bitrate=bitrate or "3M")
            if codec == "libx264":
                self.profile.update(preset=_CPU_RECORDING["preset"], threads=_CPU_RECORDING["threads"])
        self._abort = threading.Event()
        self._stopping = threading.Event()
        self._captured = threading.Event()
        self._final = threading.Event()
        self._thread = None
        self._proc = None
        self._end_ns = None
        # GPU cold-start may take ~700 ms when multiple sessions open together.
        # The ring writer cannot wait. Reserve up to 1.6 s, allocated on demand.
        self._frames = queue.Queue(maxsize=96)
        self._stats = dict(
            frames=0,
            captured_frames=0,
            dropped_frames=0,
            last_frame_ns=0,
            source_seq_gaps=0,
            recovered_frames=0,
            queue_overflows=0,
            queue_peak=0,
            duplicated_frames=0,
            blank_frames=0,
            resampled_out=0,
            audio_samples=0,
            audio_missing_samples=0,
            audio_underruns=0,
            drift_corrections_samples=0,
            peak_abs_audio_drift_ms=0.0,
            segments=0,
            bytes=0,
        )
        self._errors: list[str] = []
        self._segments: list[dict] = []
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("recorder already started")
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(self.out.iterdir()):
            raise FileExistsError(f"recording directory must be empty: {self.out}")
        self._thread = threading.Thread(target=self._run, name="gh-recorder", daemon=True)
        self._thread.start()

    def status(self) -> dict:
        with self._lock:
            stats = self._stats.copy()
            errors = list(self._errors)
        stats.update(
            ok=not errors,
            running=self._thread is not None and not self._final.is_set(),
            errors=errors,
            queue_depth=self._frames.qsize(),
            **self.profile,
            start_ns=self.start_ns,
            offset_ms=self.offset_ms,
            end_ns=self._end_ns,
        )
        return stats

    def stop(self, end_ns: int | None = None) -> dict:
        if self._thread is None:
            raise RuntimeError("recorder not started")
        if not self._stopping.is_set():
            self._end_ns = max(self.start_ns, min(_now(), end_ns if end_ns is not None else _now()))
            self._stopping.set()
        self._thread.join(timeout=25)
        if self._thread.is_alive():
            self._error("encoder shutdown timeout")
            self._kill()
            self._thread.join(timeout=4)
        return self.status()

    def _error(self, message: str) -> None:
        with self._lock:
            self._errors.append(message[:400])
        self._abort.set()

    def _kill(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                self._proc.kill()

    def _command(self, audio_fd: int) -> list[str]:
        return [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-n",
            "-filter_threads",
            "1",
            "-thread_queue_size",
            "8",
            "-f",
            "rawvideo",
            "-video_size",
            f"{self._width}x{self._height}",
            "-pixel_format",
            "bgra",
            "-framerate",
            str(self.fps),
            "-i",
            "pipe:0",
            "-thread_queue_size",
            "64",
            "-analyzeduration",
            "0",
            "-probesize",
            "4096",
            "-f",
            "s16le",
            "-ar",
            str(_RATE),
            "-ac",
            "2",
            "-i",
            f"pipe:{audio_fd}",
            "-map",
            "0:v",
            "-map",
            "1:a",
            *_video_args(self.profile),
            "-c:a",
            "libopus",
            "-b:a",
            "96k",
            "-vbr",
            "off",
            "-f",
            "segment",
            "-segment_format",
            "matroska",
            "-segment_time",
            str(self.segment_s),
            "-reset_timestamps",
            "1",
            "-segment_list_type",
            "csv",
            "-segment_list",
            "segments.csv",
            "part-%06d.mkv",
        ]

    def _capture(self, fb: mmap.mmap) -> None:
        # GhFrameHeader publishes write_seq last. The previous slot is stable
        # until the writer has completed slot_count - 1 further frames.
        with (self.out / "gaps.csv").open("x", newline="") as gaps:
            writer = csv.writer(gaps)
            writer.writerow(("first_seq", "last_seq", "detected_host_ns", "cause"))
            self._poll(fb, writer)

    def _poll(self, fb: mmap.mmap, gaps) -> None:
        size = self._width * self._height * 4
        seen = 0
        while not self._stopping.is_set() and not self._abort.is_set():
            seq, slot, new_seq, _, stamp = struct.unpack_from("<5Q", fb, 32)
            if seq == 0 or seq == seen or slot != (seq - 1) % self._slots or stamp < self.start_ns:
                self._stopping.wait(0.002)
                continue
            if stamp > _now() + 2_000_000:
                raise RuntimeError("capture timestamp is not in the host clock domain")
            if seen and seq < seen:
                raise RuntimeError("framebuffer sequence restarted")
            # The updated v1 writer publishes per-slot times in the 32
            # previously reserved bytes. Legacy zero tails expose only latest.
            timed = self._slots == 4 and struct.unpack_from("<Q", fb, 96 + slot * 8)[0] == stamp
            earliest = max(1, seq - self._slots + 2) if timed else seq
            if seen and earliest > seen + 1:
                gaps.writerow((seen + 1, earliest - 1, _now(), "source_seq_gap"))
                self._stats["source_seq_gaps"] += earliest - seen - 1
                self._stats["dropped_frames"] += earliest - seen - 1
            for n in range(max(seen + 1, earliest), seq + 1):
                pos = (n - 1) % self._slots
                ts = struct.unpack_from("<Q", fb, 96 + pos * 8)[0] if timed else stamp
                if not seen and (not ts or ts < self.start_ns):
                    continue
                if self._frames.full():
                    gaps.writerow((n, n, _now(), "queue_overflow"))
                    self._stats["queue_overflows"] += 1
                    self._stats["dropped_frames"] += 1
                    continue
                start = _HEADER + pos * size
                raw = fb[start : start + size]
                # A newer source may have wrapped during the read. Never
                # attach a historical time or change sequence to new pixels.
                if (
                    not ts
                    or ts > stamp
                    or ts <= self._stats["last_frame_ns"]
                    or struct.unpack_from("<Q", fb, 32)[0] - n >= self._slots - 1
                    or (timed and struct.unpack_from("<Q", fb, 96 + pos * 8)[0] != ts)
                ):
                    gaps.writerow((n, n, _now(), "slot_overwritten"))
                    self._stats["source_seq_gaps"] += 1
                    self._stats["dropped_frames"] += 1
                    continue
                self._frames.put_nowait((n, new_seq if n == seq else "", ts, raw))
                self._stats["queue_peak"] = max(self._stats["queue_peak"], self._frames.qsize())
                self._stats["captured_frames"] += 1
                self._stats["last_frame_ns"] = ts
                if n < seq:
                    self._stats["recovered_frames"] += 1
            seen = seq

    def _video(self, pipe) -> None:
        with pipe, (self.out / "frames.csv").open("x", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(
                (
                    "index",
                    "segment",
                    "pts_ns",
                    "match_ns",
                    "source_seq",
                    "new_frame_seq",
                    "source_host_ns",
                    "kind",
                )
            )
            last = (0, 0, 0, bytes(self._width * self._height * 4))
            index = 0

            def emit(frame: tuple, kind: str) -> None:
                nonlocal index
                seq, new_seq, ts, raw = frame
                _write(pipe.fileno(), raw)
                pts = index * _NS // self.fps
                writer.writerow(
                    (
                        index,
                        index // (self.segment_s * self.fps),
                        pts,
                        self.offset_ms * 1_000_000 + pts,
                        seq,
                        new_seq,
                        ts,
                        kind,
                    )
                )
                index += 1
                self._stats["frames"] = index
                if kind == "repeat":
                    self._stats["duplicated_frames"] += 1
                elif kind == "blank":
                    self._stats["blank_frames"] += 1
                if index % self.fps == 0:
                    fp.flush()

            def pad(until: int) -> None:
                while index < until and not self._abort.is_set():
                    emit(last, "repeat" if last[0] else "blank")

            while not self._abort.is_set():
                try:
                    frame = self._frames.get(timeout=0.03)
                except queue.Empty:
                    if self._captured.is_set() and self._frames.empty():
                        break
                    # Keep audio & video pipes advancing during source stalls.
                    pad(max(0, (_now() - self.start_ns - 150_000_000) * self.fps // _NS))
                    continue
                ts = frame[2]
                if self._end_ns is not None and ts >= self._end_ns:
                    continue
                target = (ts - self.start_ns) * self.fps // _NS
                if target < index:
                    self._stats["resampled_out"] += 1
                    continue
                pad(target)
                emit(frame, "capture")
                last = frame
            if self._end_ns is not None:
                pad(((self._end_ns - self.start_ns) * self.fps + _NS - 1) // _NS)

    def _audio(self, audio: mmap.mmap, pipe) -> None:
        # Use chunk-end timestamps rather than the wall clock when FFmpeg reads.
        # A 100 ms lag lets the source ring accumulate complete 20 ms chunks.
        with pipe, (self.out / "audio.csv").open("x", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(
                (
                    "pts_sample",
                    "samples",
                    "source_first",
                    "ring_total",
                    "ring_host_ns",
                    "drift_samples",
                    "adjust_samples",
                    "missing_samples",
                    "underruns",
                )
            )
            out = 0
            cursor = None
            last_total = 0
            initial_underruns = struct.unpack_from("<Q", audio, 48)[0]
            while not self._abort.is_set():
                end = self._end_ns
                limit = (
                    ((end if end is not None else _now() - 100_000_000) - self.start_ns) * _RATE // _NS
                )
                if end is not None and out >= limit:
                    break
                if end is None and out + _CHUNK > limit:
                    self._stopping.wait(0.005)
                    continue
                count = min(_CHUNK, limit - out)
                total, stamp, underruns = struct.unpack_from("<3Q", audio, 32)
                if end is not None and stamp < end and _now() < end + 40_000_000:
                    # PulseAudio publishes in 20 ms chunks. Wait briefly for
                    # the final partial chunk rather than pad it prematurely.
                    time.sleep(0.002)
                    continue
                if total < last_total:
                    raise RuntimeError("audio sequence restarted")
                last_total = total
                want = total - round((stamp - self.start_ns) * _RATE / _NS) + out if stamp else 0
                drift = want - cursor if cursor is not None and stamp else 0
                adjust = 0
                if cursor is None:
                    cursor = want
                # Ignore sub-chunk scheduling jitter. A larger drift signals a
                # discontinuity. Re-anchor after it and retain the exact change.
                if abs(drift) > _CHUNK * 2 and stamp:
                    adjust = drift
                    self._stats["drift_corrections_samples"] += abs(adjust)
                    cursor = want
                raw, missing = _pcm(audio, self._ring, total, cursor, count)
                _write(pipe.fileno(), raw)
                writer.writerow((out, count, cursor, total, stamp, drift, adjust, missing, underruns))
                if stamp:
                    cursor += count
                else:
                    cursor = None
                out += count
                self._stats["audio_samples"] = out
                self._stats["audio_missing_samples"] += missing
                self._stats["audio_underruns"] = max(0, underruns - initial_underruns)
                self._stats["peak_abs_audio_drift_ms"] = max(
                    self._stats["peak_abs_audio_drift_ms"], round(abs(drift) * 1000 / _RATE, 3)
                )
                if out % _RATE == 0:
                    fp.flush()

    def _index(self, final: bool) -> None:
        # Only hash closed files. The final file may still be in progress when
        # FFmpeg lists it, so defer that one until the process has exited.
        for part in range(len(self._segments), 1_000_000):
            path = self.out / f"part-{part:06d}.mkv"
            if not path.exists() or (
                not final and not (self.out / f"part-{part + 1:06d}.mkv").exists()
            ):
                return
            digest = hashlib.sha256()
            with path.open("rb") as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    digest.update(block)
            size = path.stat().st_size
            if not size:
                raise RuntimeError(f"empty recording segment {part}")
            # Opus pre-skip may shift the first video PTS by a few ms.
            # Archive actual mux timestamps alongside the nominal CFR mapping.
            stream_info = json.loads(
                sp.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-count_packets",
                        "-of",
                        "json",
                        "-show_entries",
                        "stream=codec_type,codec_name,r_frame_rate,start_time,"
                        "nb_read_packets,sample_rate,channels",
                        str(path),
                    ],
                    stderr=sp.PIPE,
                    timeout=12,
                )
            )
            streams = {s["codec_type"]: s for s in stream_info["streams"]}
            video, audio = streams["video"], streams["audio"]
            expected_codec = "h264" if self.codec == "libx264" else self.codec.removesuffix("_nvenc")
            if video["codec_name"] != expected_codec or video["r_frame_rate"] != f"{self.fps}/1":
                raise RuntimeError(f"unexpected video stream in part {part}")
            if (
                audio["codec_name"] != "opus"
                or int(audio["channels"]) != 2
                or int(audio["sample_rate"]) != _RATE
            ):
                raise RuntimeError(f"unexpected audio stream in part {part}")
            first = part * self.segment_s * self.fps
            frames = int(video["nb_read_packets"])
            expected = min(self.segment_s * self.fps, self._stats["frames"] - first)
            if frames < 1 or frames != expected:
                raise RuntimeError(f"part {part} contains {frames} video frames, expected {expected}")
            item = dict(
                file=path.name,
                bytes=size,
                sha256=digest.hexdigest(),
                first_frame=first,
                frame_count=frames,
                match_ms=self.offset_ms + part * self.segment_s * 1000,
                video_first_pts_s=video.get("start_time"),
                audio_first_pts_s=audio.get("start_time"),
                audio_packets=int(audio.get("nb_read_packets", 0)),
            )
            self._segments.append(item)
            self._stats["segments"] += 1
            self._stats["bytes"] += size
            with (self.out / "index.jsonl").open("a", encoding="utf-8") as index:
                print(json.dumps(item), file=index)

    def _worker(self, func, *args) -> None:
        try:
            func(*args)
        except Exception as exc:
            self._error(f"{func.__name__}: {type(exc).__name__}: {exc}")
        finally:
            if func == self._capture:
                self._captured.set()

    def _session(self, fb, audio, stack) -> None:
        magic, version, w, h, stride, slots, fmt, _ = struct.unpack_from("<8I", fb)
        if not (
            magic == 0x47484642
            and version == 1
            and fmt == 1
            and stride == w * 4
            and 0 < w <= 4096
            and 0 < h <= 4096
            and 2 <= slots <= 16
            and len(fb) == _HEADER + slots * stride * h
        ):
            raise ValueError("invalid framebuffer IPC header")
        self._width, self._height, self._slots = w, h, slots
        self._frames.maxsize = min(96, 384 * 1024 * 1024 // (stride * h))
        magic, version, rate, ch, fmt, self._ring = struct.unpack_from("<6I", audio)
        if (
            (magic, version, rate, ch, fmt) != (0x47484155, 1, _RATE, 2, 1)
            or self._ring < _CHUNK * 2
            or len(audio) != _HEADER + self._ring * 4
        ):
            raise ValueError("invalid audio IPC header")
        self._stats.update(width=w, height=h, queue_capacity=self._frames.maxsize)
        _json(
            self.out / "metadata.json",
            dict(
                version=1,
                width=w,
                height=h,
                clock="CLOCK_MONOTONIC_RAW",
                start_ns=self.start_ns,
                offset_ms=self.offset_ms,
                **self.profile,
                audio_codec="opus",
                audio_bitrate="96k",
                sample_rate=_RATE,
            ),
        )
        read_fd, write_fd = os.pipe()
        writer = stack.enter_context(os.fdopen(write_fd, "wb", buffering=0))
        with os.fdopen(read_fd, "rb", buffering=0), (self.out / "ffmpeg.log").open("xb") as log:
            self._proc = sp.Popen(
                self._command(read_fd),
                cwd=self.out,
                stdin=sp.PIPE,
                pass_fds=(read_fd,),
                stderr=log,
                stdout=sp.DEVNULL,
                bufsize=0,
            )
        tasks = [(self._capture, fb), (self._video, self._proc.stdin), (self._audio, audio, writer)]
        workers = [
            threading.Thread(
                target=self._worker, args=task, name=f"gh-record-{task[0].__name__}", daemon=True
            )
            for task in tasks
        ]
        try:
            for thread in workers:
                thread.start()
            last = 0
            while any(t.is_alive() for t in workers):
                code = self._proc.poll()
                if code is not None and not self._stopping.is_set():
                    raise RuntimeError(f"ffmpeg exited early ({code})")
                if self._abort.is_set():
                    self._kill()
                    break
                if _now() - last >= _NS:
                    self._index(final=False)
                    _json(self.out / "status.json", self.status())
                    last = _now()
                workers[1].join(timeout=0.1)
                if not workers[1].is_alive():
                    workers[2].join(timeout=0.1)
            rc = self._proc.wait(timeout=10)
            if rc != 0:
                self._error(f"ffmpeg exit {rc}, see ffmpeg.log")
        finally:
            if self._proc.poll() is None:
                self._abort.set()
                self._kill()
                self._proc.wait(timeout=3)
            for thread in workers:
                if thread.ident is not None:
                    thread.join(timeout=2)
        self._index(final=True)
        if self._end_ns is not None:
            dt = self._end_ns - self.start_ns
            expected = (dt * self.fps + _NS - 1) // _NS
            self._stats["postroll_frames"] = max(0, self._stats["frames"] - expected)
            self._stats["postroll_audio_samples"] = max(
                0, self._stats["audio_samples"] - dt * _RATE // _NS
            )
        if sum(s["frame_count"] for s in self._segments) != self._stats["frames"]:
            self._error("segment index does not account for all submitted video frames")
        if not self._segments or not self._stats["captured_frames"]:
            self._error("recording contains no valid source video")
        if self._stats["audio_missing_samples"] >= self._stats["audio_samples"]:
            self._error("recording contains no valid source audio")

    def _run(self) -> None:
        try:
            with contextlib.ExitStack() as stack:
                fb = stack.enter_context(_map(self.ipc / "fb.shm"))
                audio = stack.enter_context(_map(self.ipc / "audio.shm"))
                self._session(fb, audio, stack)
        except Exception as exc:
            self._error(f"{type(exc).__name__}: {exc}")
        finally:
            self._final.set()
            try:
                _json(self.out / "status.json", self.status())
            except Exception as exc:
                self._error(f"status persistence failed: {exc}")
