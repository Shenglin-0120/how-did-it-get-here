"""Minimal raw hardware driver SDK for GetHere sandbox (zero MC-specific logic).

Native shells inherit GETHERE_INPUT_FD. When spawning a device client from
Python, include pass_fds=(int(os.environ["GETHERE_INPUT_FD"]),) if set.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import mmap
import os
import socket
import struct
from typing import Any

import numpy as np

FB_HDR_FMT = "<8I8Q"
FB_HDR_SIZE = 128
AUDIO_HDR_FMT = "<6I2f8Q"
AUDIO_HDR_SIZE = 128


class UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP/1.1 client over an AF_UNIX socket (for host llm_proxy_d inside --network=none)."""

    def __init__(self, unix_sock: str, timeout: float = 120.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._unix_sock = unix_sock

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._unix_sock)
        self.sock = sock


class GetHereClient:
    def __init__(self, ipc_dir: str = "/run/gethere/ipc") -> None:
        self.ipc_dir = ipc_dir
        self._fb_fd = os.open(os.path.join(ipc_dir, "fb.shm"), os.O_RDONLY)
        self._fb_mm = mmap.mmap(self._fb_fd, 0, access=mmap.ACCESS_READ)

        audio_path = os.path.join(ipc_dir, "audio.shm")
        self._audio_fd: int | None = None
        self._audio_mm: mmap.mmap | None = None
        if os.path.exists(audio_path):
            self._audio_fd = os.open(audio_path, os.O_RDONLY)
            self._audio_mm = mmap.mmap(self._audio_fd, 0, access=mmap.ACCESS_READ)

        inherited = os.environ.get("GETHERE_INPUT_FD")
        if inherited is None:
            self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock.connect(os.path.join(ipc_dir, "input.sock"))
        else:
            # Native passes one connected stream per command. Closing a client
            # must not consume the inherited descriptor for subsequent clients.
            self._sock = socket.fromfd(int(inherited), socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock_r = self._sock.makefile("r", encoding="utf-8")

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.send({"op": "release_all"})
        self._sock_r.close()
        self._sock.close()
        self._fb_mm.close()
        os.close(self._fb_fd)
        if self._audio_mm is not None:
            self._audio_mm.close()
        if self._audio_fd is not None:
            os.close(self._audio_fd)

    def read_frame_header(self) -> dict[str, int]:
        vals = struct.unpack_from(FB_HDR_FMT, self._fb_mm, 0)
        return {
            "magic": vals[0],
            "version": vals[1],
            "width": vals[2],
            "height": vals[3],
            "stride": vals[4],
            "slot_count": vals[5],
            "pixel_format": vals[6],
            "match_phase": vals[7],
            "write_seq": vals[8],
            "active_slot": vals[9],
            "new_frame_seq": vals[10],
            "pixel_hash": vals[11],
            "host_mono_ns": vals[12],
            "wall_elapsed_ms": vals[13],
            "wall_budget_ms": vals[14],
            "last_new_dt_us": vals[15],
        }

    def read_frame_rgb(self) -> tuple[dict[str, int], np.ndarray]:
        hdr = self.read_frame_header()
        w, h, slot = hdr["width"], hdr["height"], hdr["active_slot"]
        nbytes = w * h * 4
        off = FB_HDR_SIZE + slot * nbytes
        raw = self._fb_mm[off : off + nbytes]
        bgra = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 4))
        rgb = bgra[:, :, [2, 1, 0]].copy()
        return hdr, rgb

    def read_audio_header(self) -> dict[str, Any] | None:
        if self._audio_mm is None:
            return None
        vals = struct.unpack_from(AUDIO_HDR_FMT, self._audio_mm, 0)
        return {
            "magic": vals[0],
            "version": vals[1],
            "sample_rate": vals[2],
            "channels": vals[3],
            "sample_format": vals[4],
            "ring_frames": vals[5],
            "rms_left": vals[6],
            "rms_right": vals[7],
            "total_frames": vals[8],
            "host_mono_ns": vals[9],
            "underrun_count": vals[10],
        }

    def read_audio_recent(self, num_frames: int = 4800) -> tuple[dict[str, Any], np.ndarray] | None:
        if self._audio_mm is None:
            return None
        hdr = self.read_audio_header()
        assert hdr is not None
        ring_frames = hdr["ring_frames"]
        total = hdr["total_frames"]
        n = min(num_frames, ring_frames, total)
        if n <= 0:
            return hdr, np.zeros((0, 2), dtype=np.int16)
        end = total % ring_frames
        start = (total - n) % ring_frames
        pcm_all = np.frombuffer(
            self._audio_mm, dtype=np.int16, count=ring_frames * 2, offset=AUDIO_HDR_SIZE
        ).reshape((ring_frames, 2))
        if start < end:
            out = pcm_all[start:end].copy()
        else:
            out = np.concatenate([pcm_all[start:], pcm_all[:end]], axis=0)
        return hdr, out

    def send(self, cmd: dict[str, Any]) -> dict[str, Any]:
        line = json.dumps(cmd, separators=(",", ":")) + "\n"
        self._sock.sendall(line.encode("utf-8"))
        resp = self._sock_r.readline()
        return json.loads(resp) if resp else {"ok": False, "err": "eof"}
