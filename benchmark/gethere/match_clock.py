#!/usr/bin/env python3
"""
match_clock: Unified 128-byte memory-mapped Match Lifecycle & Clock Controller (clock.shm).

Single source of truth shared read-only by capture_d, input_d, and judge_d,
and mutated ONLY by the trusted host orchestrator (never mounted into gethere-agent).

Lifecycle phases (strictly monotonic):
  0 = BOOTING   (MC starting; inputs hard-blocked; wall_elapsed_ms = 0)
  1 = READY     (First playable Survival HUD confirmed; inputs still blocked)
  2 = RUNNING   (Clock ticking from start_mono_ns/start_utc_ns; inputs allowed until deadline)
  3 = TIMEOUT   (Budget reached or target reached; input_d immediately releases all keys & rejects input)
  4 = SETTLING  (Flushing final save & authoritative judge reconciliation)
  5 = FINISHED  (Final verified score frozen)
"""

from __future__ import annotations

import json
import mmap
import os
import struct
import time
from pathlib import Path
from typing import Any

GH_CLOCK_MAGIC = 0x4748434B  # "GHCK"
GH_IPC_VERSION = 1

PHASE_BOOTING = 0
PHASE_READY = 1
PHASE_RUNNING = 2
PHASE_TIMEOUT = 3
PHASE_SETTLING = 4
PHASE_FINISHED = 5

PHASE_NAMES = {
    PHASE_BOOTING: "BOOTING",
    PHASE_READY: "READY",
    PHASE_RUNNING: "RUNNING",
    PHASE_TIMEOUT: "TIMEOUT",
    PHASE_SETTLING: "SETTLING",
    PHASE_FINISHED: "FINISHED",
}

STOP_NONE = 0
STOP_TIMEOUT = 1
STOP_TARGET_REACHED = 2
STOP_MANUAL = 3
STOP_INTEGRITY = 4

STOP_NAMES = {
    STOP_NONE: "none",
    STOP_TIMEOUT: "timeout",
    STOP_TARGET_REACHED: "target_reached",
    STOP_MANUAL: "manual",
    STOP_INTEGRITY: "integrity_violation",
}

# Matches GhMatchClock in native/gethere_ipc.h: 4 x uint32 + 12 x uint64 = 112 bytes (padded to 128)
CLOCK_FMT = "<4I12Q"
CLOCK_SIZE = 128


def mono_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def utc_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_REALTIME)


class MatchClock:
    def __init__(self, path: str | Path, writable: bool = False, budget_ms: int = 3600_000) -> None:
        self.path = Path(path)
        self.writable = writable
        self._lifecycle_log = self.path.parent / "lifecycle.jsonl"

        if writable:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            exists_valid = self.path.exists() and self.path.stat().st_size >= CLOCK_SIZE
            flags = os.O_RDWR | os.O_CREAT
            self._fd = os.open(str(self.path), flags, 0o644)
            os.ftruncate(self._fd, CLOCK_SIZE)
            self._mm = mmap.mmap(self._fd, CLOCK_SIZE, access=mmap.ACCESS_WRITE)
            if not exists_valid or struct.unpack_from("<I", self._mm, 0)[0] != GH_CLOCK_MAGIC:
                self._write_raw(
                    phase=PHASE_BOOTING,
                    stop_reason=STOP_NONE,
                    budget_ms=budget_ms,
                    start_mono_ns=0,
                    start_utc_ns=0,
                    deadline_mono_ns=0,
                    deadline_utc_ns=0,
                    end_mono_ns=0,
                    end_utc_ns=0,
                )
                self._log_transition(PHASE_BOOTING, STOP_NONE, "init")
        else:
            self._fd = os.open(str(self.path), os.O_RDONLY)
            self._mm = mmap.mmap(self._fd, CLOCK_SIZE, access=mmap.ACCESS_READ)

    def close(self) -> None:
        if getattr(self, "_mm", None) is not None:
            self._mm.close()
            self._mm = None
        if getattr(self, "_fd", None) is not None:
            os.close(self._fd)
            self._fd = None

    def _write_raw(
        self,
        *,
        phase: int,
        stop_reason: int,
        budget_ms: int,
        start_mono_ns: int,
        start_utc_ns: int,
        deadline_mono_ns: int,
        deadline_utc_ns: int,
        end_mono_ns: int,
        end_utc_ns: int,
    ) -> None:
        # Write payload fields first, then phase last for clean reader visibility
        struct.pack_into(
            CLOCK_FMT,
            self._mm,
            0,
            GH_CLOCK_MAGIC,
            GH_IPC_VERSION,
            phase,
            stop_reason,
            budget_ms,
            start_mono_ns,
            start_utc_ns,
            deadline_mono_ns,
            deadline_utc_ns,
            end_mono_ns,
            end_utc_ns,
            0,
            0,
            0,
            0,
            0,
        )

    def _log_transition(self, phase: int, stop_reason: int, note: str = "") -> None:
        rec = {
            "host_mono_ns": mono_ns(),
            "host_utc_ns": utc_ns(),
            "phase": PHASE_NAMES.get(phase, str(phase)),
            "phase_code": phase,
            "stop_reason": STOP_NAMES.get(stop_reason, str(stop_reason)),
            "note": note,
        }
        try:
            with self._lifecycle_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except Exception:
            pass

    def read(self) -> dict[str, Any]:
        vals = struct.unpack_from(CLOCK_FMT, self._mm, 0)
        phase = vals[2]
        stop_reason = vals[3]
        budget_ms = vals[4]
        start_m = vals[5]
        start_u = vals[6]
        dead_m = vals[7]
        dead_u = vals[8]
        end_m = vals[9]
        end_u = vals[10]

        now_m = mono_ns()
        eff_phase = phase
        if phase == PHASE_RUNNING and dead_m > 0 and now_m >= dead_m:
            eff_phase = PHASE_TIMEOUT

        if eff_phase < PHASE_RUNNING or start_m == 0:
            elapsed_ms = 0
        elif eff_phase == PHASE_RUNNING:
            elapsed_ms = max(0, (now_m - start_m) // 1_000_000)
        else:
            ref_end = end_m if end_m > 0 else (dead_m if dead_m > 0 else now_m)
            elapsed_ms = max(0, (ref_end - start_m) // 1_000_000)
            if budget_ms > 0 and stop_reason == STOP_TIMEOUT:
                elapsed_ms = min(elapsed_ms, budget_ms)

        return {
            "magic": vals[0],
            "version": vals[1],
            "phase": eff_phase,
            "phase_name": PHASE_NAMES.get(eff_phase, "UNKNOWN"),
            "raw_phase": phase,
            "stop_reason": stop_reason,
            "stop_reason_name": STOP_NAMES.get(stop_reason, "unknown"),
            "budget_ms": budget_ms,
            "start_mono_ns": start_m,
            "start_utc_ns": start_u,
            "deadline_mono_ns": dead_m,
            "deadline_utc_ns": dead_u,
            "end_mono_ns": end_m,
            "end_utc_ns": end_u,
            "wall_elapsed_ms": elapsed_ms,
        }

    def set_ready(self, note: str = "first_playable_frame") -> dict[str, Any]:
        assert self.writable
        cur = self.read()
        if cur["raw_phase"] < PHASE_READY:
            self._write_raw(
                phase=PHASE_READY,
                stop_reason=cur["stop_reason"],
                budget_ms=cur["budget_ms"],
                start_mono_ns=0,
                start_utc_ns=0,
                deadline_mono_ns=0,
                deadline_utc_ns=0,
                end_mono_ns=0,
                end_utc_ns=0,
            )
            self._log_transition(PHASE_READY, STOP_NONE, note)
        return self.read()

    def start_running(self, note: str = "clock_started") -> dict[str, Any]:
        assert self.writable
        cur = self.read()
        if cur["raw_phase"] < PHASE_RUNNING:
            now_m = mono_ns()
            now_u = utc_ns()
            b_ns = cur["budget_ms"] * 1_000_000
            dead_m = (now_m + b_ns) if b_ns > 0 else 0
            dead_u = (now_u + b_ns) if b_ns > 0 else 0
            self._write_raw(
                phase=PHASE_RUNNING,
                stop_reason=STOP_NONE,
                budget_ms=cur["budget_ms"],
                start_mono_ns=now_m,
                start_utc_ns=now_u,
                deadline_mono_ns=dead_m,
                deadline_utc_ns=dead_u,
                end_mono_ns=0,
                end_utc_ns=0,
            )
            self._log_transition(PHASE_RUNNING, STOP_NONE, note)
        return self.read()

    def freeze_timeout(self, stop_reason: int = STOP_TIMEOUT, note: str = "") -> dict[str, Any]:
        assert self.writable
        cur = self.read()
        if cur["raw_phase"] < PHASE_TIMEOUT:
            now_m = mono_ns()
            now_u = utc_ns()
            end_m = min(now_m, cur["deadline_mono_ns"]) if cur["deadline_mono_ns"] > 0 else now_m
            end_u = min(now_u, cur["deadline_utc_ns"]) if cur["deadline_utc_ns"] > 0 else now_u
            self._write_raw(
                phase=PHASE_TIMEOUT,
                stop_reason=stop_reason,
                budget_ms=cur["budget_ms"],
                start_mono_ns=cur["start_mono_ns"],
                start_utc_ns=cur["start_utc_ns"],
                deadline_mono_ns=cur["deadline_mono_ns"],
                deadline_utc_ns=cur["deadline_utc_ns"],
                end_mono_ns=end_m,
                end_utc_ns=end_u,
            )
            self._log_transition(PHASE_TIMEOUT, stop_reason, note)
        return self.read()

    def set_settling(self, note: str = "flushing_saves") -> dict[str, Any]:
        assert self.writable
        cur = self.read()
        if cur["raw_phase"] < PHASE_TIMEOUT:
            self.freeze_timeout(STOP_MANUAL, "auto_freeze_before_settling")
            cur = self.read()
        if cur["raw_phase"] < PHASE_SETTLING:
            self._write_raw(
                phase=PHASE_SETTLING,
                stop_reason=cur["stop_reason"],
                budget_ms=cur["budget_ms"],
                start_mono_ns=cur["start_mono_ns"],
                start_utc_ns=cur["start_utc_ns"],
                deadline_mono_ns=cur["deadline_mono_ns"],
                deadline_utc_ns=cur["deadline_utc_ns"],
                end_mono_ns=cur["end_mono_ns"],
                end_utc_ns=cur["end_utc_ns"],
            )
            self._log_transition(PHASE_SETTLING, cur["stop_reason"], note)
        return self.read()

    def set_finished(self, note: str = "reconciled") -> dict[str, Any]:
        assert self.writable
        cur = self.read()
        if cur["raw_phase"] < PHASE_FINISHED:
            self._write_raw(
                phase=PHASE_FINISHED,
                stop_reason=cur["stop_reason"],
                budget_ms=cur["budget_ms"],
                start_mono_ns=cur["start_mono_ns"],
                start_utc_ns=cur["start_utc_ns"],
                deadline_mono_ns=cur["deadline_mono_ns"],
                deadline_utc_ns=cur["deadline_utc_ns"],
                end_mono_ns=cur["end_mono_ns"],
                end_utc_ns=cur["end_utc_ns"],
            )
            self._log_transition(PHASE_FINISHED, cur["stop_reason"], note)
        return self.read()
