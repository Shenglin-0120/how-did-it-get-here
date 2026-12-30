#!/usr/bin/env python3
"""
judge_d: Zero-Mod Dual-Source Advancement & Stats Verifier + Read-Only Control-Plane API.

Strict separation of Provisional Realtime Forecasts vs. Authoritative Verified Scores:
  1. Provisional Realtime (<50ms, logs/latest.log):
       Tracks in-budget live advancement broadcasts for real-time dashboards and
       early-stop settling triggers. NEVER blindly trusted as final official score!
  2. Authoritative Verified Score (saves/.../players/advancements/*.json):
       - Recomputed authoritatively from official Mojang save JSON on every flush
         and finalized on shutdown.
       - Any realtime log entry NOT confirmed in the final save is RETRACTED into
         `retracted_unverified` and NEVER counted in `verified_count` / `unlocked_count`.
       - Every verified advancement's completion timestamp is checked against the
         unified MatchClock budget deadline (`deadline_mono_ns` for realtime-captured
         unlocks; actual parsed Mojang UTC `criteria_timestamps` for silent unlocks
         such as `announce_to_chat=false` roots — NOT discovery time!).
       - Anything completed strictly after deadline is recorded in `after_deadline`
         and excluded from `verified_in_budget` / official ranking score.
  3. Read-Only Host Control-Plane Unix Socket (`telemetry/judge.sock`, NEVER in agent sandbox):
       GET /health, GET /state, GET /advancements, GET /timeline, GET /events (SSE)
"""

from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import json
import math
import os
import queue
import re
import signal
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if __package__:
    from .match_clock import MatchClock, PHASE_RUNNING, PHASE_TIMEOUT, mono_ns, utc_ns
else:
    from match_clock import MatchClock, PHASE_RUNNING, PHASE_TIMEOUT, mono_ns, utc_ns

# Matches both MC 26.x ("[Server thread/INFO]: System chat: <p> has ...") and legacy 1.20/1.21
ADV_LOG_RE = re.compile(
    r"\[Server thread/INFO\]:\s+(?:System chat:\s+)?"
    r"(?P<player>\S+)\s+has\s+"
    r"(?P<kind>made the advancement|reached the goal|completed the challenge)\s+"
    r"\[(?P<title>.+?)\]\s*$"
)
OVERLOAD_RE = re.compile(
    r"Can't keep up! Is the server overloaded\? Running (\d+)ms or (\d+) ticks behind"
)
# Matches player chat lines so an agent typing cheat phrases into chat cannot spoof integrity violations
PLAYER_CHAT_RE = re.compile(r"(?:\[Not Secure\]\s+)?<[A-Za-z0-9_]{1,32}>")
INTEGRITY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("lan_opened", re.compile(r"Started serving on \d+|Local game hosted on port \d+")),
    ("gamemode_changed", re.compile(r"Set own game mode to|Changed .*'s game mode to")),
    ("difficulty_changed", re.compile(r"The difficulty has been set to")),
    ("command_granted_adv", re.compile(r"Granted the advancement \[")),
    (
        "command_cheat",
        re.compile(
            r"Gave \d+ \[|Teleported \S+ to |Applied effect .+ to |Summoned new |"
            r"Set the time to |Gamerule \S+ is now set to "
        ),
    ),
]


def parse_mc_utc_epoch_s(ts_str: str) -> float | None:
    """Parse Mojang save timestamp 'YYYY-MM-DD HH:MM:SS +0000' -> UTC POSIX seconds."""
    if not ts_str or not isinstance(ts_str, str):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(ts_str.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return None


def inspect_level_integrity(world_dir: Path) -> list[str]:
    lvl = world_dir / "level.dat"
    if not lvl.exists():
        return []
    issues: list[str] = []
    try:
        raw = gzip.decompress(lvl.read_bytes())
        if b"\x01\x00\x0dallowCommands\x01" in raw:
            issues.append("level_dat:allowCommands_enabled")
        if b"\x01\x00\x10DifficultyLocked\x00" in raw:
            issues.append("level_dat:difficulty_unlocked")
    except Exception:
        pass
    return issues


def workspace_digest(ws_dir: Path | None) -> dict[str, Any]:
    if ws_dir is None or not ws_dir.is_dir():
        # The world container normally has no workspace mount. Missing evidence
        # must not be interpreted as the agent having written zero programs.
        return {
            "source_files": None,
            "source_bytes": None,
            "sha256": None,
            "source": "host_trace" if ws_dir is None else "unavailable",
        }
    h = hashlib.sha256()
    count = 0
    total_bytes = 0
    for p in sorted(ws_dir.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = str(p.relative_to(ws_dir))
        if rel.startswith("target/") or "/target/" in rel or rel.startswith(".git/"):
            continue
        if p.suffix in (".rs", ".py", ".c", ".cpp", ".h", ".toml", ".sh", ".md"):
            count += 1
            data = p.read_bytes()
            total_bytes += len(data)
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(hashlib.sha256(data).digest())
    return {"source_files": count, "source_bytes": total_bytes, "sha256": h.hexdigest()[:16]}


def parse_authoritative_save(world_dir: Path, graph_nodes: dict[str, Any]) -> dict[str, Any]:
    """Read vanilla advancements & stats JSON from MC 26.x (players/*) or legacy save layout."""
    adv_dirs = [world_dir / "players" / "advancements", world_dir / "advancements"]
    stats_dirs = [world_dir / "players" / "stats", world_dir / "stats"]

    unlocked: dict[str, dict[str, Any]] = {}
    partial_criteria: dict[str, dict[str, Any]] = {}
    save_file_found = False

    for adv_dir in adv_dirs:
        if not adv_dir.exists():
            continue
        for jf in sorted(adv_dir.glob("*.json")):
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
                save_file_found = True
            except Exception:
                continue
            for aid, entry in data.items():
                if not isinstance(entry, dict) or aid not in graph_nodes:
                    continue
                crit = entry.get("criteria") or {}
                node = graph_nodes[aid]
                if entry.get("done"):
                    parsed_ts = [t for v in crit.values() if (t := parse_mc_utc_epoch_s(v)) is not None]
                    completed_utc_s = max(parsed_ts) if parsed_ts else None
                    unlocked[aid] = {
                        "id": aid,
                        "title_en": node["title_en"],
                        "tab": node["tab"],
                        "frame": node["frame"],
                        "criteria_timestamps": crit,
                        "completed_utc_s": completed_utc_s,
                    }
                elif crit:
                    partial_criteria[aid] = {
                        "title_en": node["title_en"],
                        "tab": node["tab"],
                        "done": len(crit),
                        "total": node["criteria_count"],
                        "completed_criteria": sorted(crit.keys()),
                    }

    stats_summary: dict[str, Any] = {
        "play_time_ticks": 0,
        "total_world_time_ticks": 0,
        "walk_one_cm": 0,
        "jump": 0,
        "deaths": 0,
        "mob_kills": 0,
        "damage_taken": 0,
        "blocks_mined_total": 0,
    }
    for stats_dir in stats_dirs:
        if not stats_dir.exists():
            continue
        for jf in sorted(stats_dir.glob("*.json")):
            try:
                sdata = json.loads(jf.read_text(encoding="utf-8"))
                st = sdata.get("stats") or {}
                custom = st.get("minecraft:custom") or {}
                mined = st.get("minecraft:mined") or {}
                stats_summary["play_time_ticks"] = max(
                    stats_summary["play_time_ticks"], int(custom.get("minecraft:play_time", 0))
                )
                stats_summary["total_world_time_ticks"] = max(
                    stats_summary["total_world_time_ticks"],
                    int(custom.get("minecraft:total_world_time", 0)),
                )
                stats_summary["walk_one_cm"] = max(
                    stats_summary["walk_one_cm"], int(custom.get("minecraft:walk_one_cm", 0))
                )
                stats_summary["jump"] = max(stats_summary["jump"], int(custom.get("minecraft:jump", 0)))
                stats_summary["deaths"] = max(
                    stats_summary["deaths"], int(custom.get("minecraft:deaths", 0))
                )
                stats_summary["mob_kills"] = max(
                    stats_summary["mob_kills"], int(custom.get("minecraft:mob_kills", 0))
                )
                stats_summary["damage_taken"] = max(
                    stats_summary["damage_taken"], int(custom.get("minecraft:damage_taken", 0))
                )
                stats_summary["blocks_mined_total"] = max(
                    stats_summary["blocks_mined_total"], sum(int(v) for v in mined.values())
                )
            except Exception:
                continue

    return {
        "save_file_found": save_file_found,
        "unlocked": unlocked,
        "partial_criteria": partial_criteria,
        "stats": stats_summary,
    }


class JudgeState:
    """Thread-safe canonical state separating provisional realtime forecasts from verified save scores."""

    def __init__(
        self,
        graph: dict[str, Any],
        out_dir: Path,
        target_advancements: list[str],
        ws_dir: Path | None,
        player_name: str = "GetHereAgent",
        clock: MatchClock | None = None,
        fallback_budget_ms: int = 0,
        baseline: dict[str, Any] | None = None,
    ) -> None:
        self.graph = graph
        self.nodes: dict[str, Any] = graph["nodes"]
        self.title_to_id: dict[str, str] = {info["title_en"]: aid for aid, info in self.nodes.items()}
        self.out_dir = out_dir
        self.summary_path = out_dir / "judge_summary.json"
        self.timeline_path = out_dir / "advancements_timeline.jsonl"
        self.overload_path = out_dir / "server_overload.jsonl"
        self.integrity_path = out_dir / "integrity_violations.jsonl"
        self.target_sentinel_path = out_dir / "target_reached.json"
        self.target_ids: list[str] = [t for t in target_advancements if t]
        self.ws_dir = ws_dir
        self.player_name = player_name
        self.clock = clock
        # Judge deadlines and wall_ms always use the current segment. Parent
        # credit is immutable, even if the child save replays announcements.
        self.baseline = baseline or {}
        self.offset_ms = self.baseline.get("offset_ms", 0)
        self.inherited = self.baseline.get("inherited_advancements", {})
        self.preexisting = set(self.baseline.get("completed_ids", ()))
        self.prestart: set[str] = set()
        if baseline is not None:
            if (
                type(self.offset_ms) is not int
                or self.offset_ms < 0
                or self.baseline.get("player_name") != player_name
                or not set(self.inherited) <= self.preexisting
                or "completed_ids" not in self.baseline
                or "offset_ms" not in self.baseline
            ):
                raise ValueError("Invalid continuation baseline or player identity")

        self._fallback_start_mono_ns = mono_ns()
        self._fallback_start_utc_ns = utc_ns()
        self._fallback_budget_ms = fallback_budget_ms

        self.lock = threading.Lock()
        # 1. Provisional realtime ledger (unverified log broadcasts)
        self.provisional_realtime: dict[str, dict[str, Any]] = {}
        # 2. Authoritative save-verified ledgers (official ranking source of truth)
        self.verified_in_budget: dict[str, dict[str, Any]] = {}
        self.after_deadline: dict[str, dict[str, Any]] = {}
        self.retracted_unverified: list[str] = []
        self.finalized: bool = False
        self.has_save_snapshot: bool = False

        self.timeline: list[dict[str, Any]] = []
        self.partial_criteria: dict[str, dict[str, Any]] = {}
        self.stats: dict[str, Any] = {
            "play_time_ticks": 0,
            "total_world_time_ticks": 0,
            "walk_one_cm": 0,
            "jump": 0,
            "deaths": 0,
            "mob_kills": 0,
            "damage_taken": 0,
            "blocks_mined_total": 0,
        }
        self.overload_count = 0
        self.integrity_violations: list[dict[str, Any]] = []
        self._integrity_keys: set[str] = set()
        self.realtime_titles_seen: set[str] = set()
        self.provisional_target_reached = False
        self.provisional_target_event: dict[str, Any] | None = None
        self.verified_target_reached = False
        self.verified_target_event: dict[str, Any] | None = None
        self.subscribers: list[queue.Queue[tuple[str, dict[str, Any]]]] = []

    def _clock_info(self, now_ns: int) -> dict[str, Any]:
        if self.clock is not None:
            return self.clock.read()
        b_ns = self._fallback_budget_ms * 1_000_000
        dead_m = (self._fallback_start_mono_ns + b_ns) if b_ns > 0 else 0
        dead_u = (self._fallback_start_utc_ns + b_ns) if b_ns > 0 else 0
        phase = PHASE_TIMEOUT if (dead_m > 0 and now_ns >= dead_m) else PHASE_RUNNING
        elapsed_ms = max(0, (now_ns - self._fallback_start_mono_ns) // 1_000_000)
        if b_ns > 0 and phase == PHASE_TIMEOUT:
            elapsed_ms = min(elapsed_ms, self._fallback_budget_ms)
        return {
            "phase": phase,
            "phase_name": "TIMEOUT" if phase == PHASE_TIMEOUT else "RUNNING",
            "budget_ms": self._fallback_budget_ms,
            "start_mono_ns": self._fallback_start_mono_ns,
            "start_utc_ns": self._fallback_start_utc_ns,
            "deadline_mono_ns": dead_m,
            "deadline_utc_ns": dead_u,
            "end_mono_ns": dead_m if phase == PHASE_TIMEOUT else 0,
            "end_utc_ns": dead_u if phase == PHASE_TIMEOUT else 0,
            "wall_elapsed_ms": elapsed_ms,
        }

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=256)
        with self.lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def _broadcast_locked(self, event_type: str, payload: dict[str, Any]) -> None:
        dead = []
        for q in self.subscribers:
            try:
                q.put_nowait((event_type, payload))
            except queue.Full:
                dead.append(q)
        for q in dead:
            self.subscribers.remove(q)

    def _append_timeline_locked(self, ev: dict[str, Any]) -> None:
        self.timeline.append(ev)
        try:
            with self.timeline_path.open("a", encoding="utf-8") as tf:
                tf.write(json.dumps(ev, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _check_provisional_target_locked(self, now_ns: int, clk: dict[str, Any]) -> None:
        if self.provisional_target_reached or not self.target_ids:
            return
        in_budget_provisional = {
            k for k, v in self.provisional_realtime.items() if v.get("within_budget", True)
        } | set(self.verified_in_budget.keys())
        if all(tid in in_budget_provisional for tid in self.target_ids):
            wall_ms = (
                max(0, (now_ns - clk["start_mono_ns"]) // 1_000_000)
                if clk["start_mono_ns"] > 0
                else clk["wall_elapsed_ms"]
            )
            self.provisional_target_reached = True
            self.provisional_target_event = {
                "target_advancements": self.target_ids,
                "host_mono_ns": now_ns,
                "wall_ms": wall_ms,
                "provisional_count": len(in_budget_provisional),
                "verified_by_save": all(tid in self.verified_in_budget for tid in self.target_ids),
            }
            tmp = self.target_sentinel_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.provisional_target_event, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(self.target_sentinel_path)
            self._broadcast_locked("target_reached", self.provisional_target_event)
            print(
                f"[judge_d] PROVISIONAL TARGET REACHED {self.target_ids} at {wall_ms}ms",
                flush=True,
            )

    def _recompute_verified_target_locked(self, now_ns: int, clk: dict[str, Any]) -> None:
        if not self.target_ids:
            self.verified_target_reached = False
            self.verified_target_event = None
            return
        if all(tid in self.verified_in_budget for tid in self.target_ids):
            if not self.verified_target_reached:
                self.verified_target_reached = True
                max_wall = max(int(self.verified_in_budget[tid]["wall_ms"]) for tid in self.target_ids)
                self.verified_target_event = {
                    "target_advancements": self.target_ids,
                    "host_mono_ns": now_ns,
                    "wall_ms": max_wall,
                    "verified_count": len(self.verified_in_budget),
                    "play_time_ticks": self.stats["play_time_ticks"],
                    "verified_by_save": True,
                }
        else:
            self.verified_target_reached = False
            self.verified_target_event = None

    def record_realtime_unlock(self, player: str, kind: str, title: str, now_ns: int) -> None:
        if self.player_name and player != self.player_name:
            return
        aid = self.title_to_id.get(title)
        if aid in self.preexisting:
            return
        node = self.nodes.get(aid) if aid else None
        ws_snap = workspace_digest(self.ws_dir)
        clk = self._clock_info(now_ns)

        # Compute exact budget membership against unified MatchClock
        start_m = clk["start_mono_ns"]
        dead_m = clk["deadline_mono_ns"]
        if self.baseline and aid and (not start_m or now_ns < start_m):
            self.prestart.add(aid)
            self.record_integrity_violation("resume_unclocked_unlock", aid, now_ns)
            return
        if aid in self.prestart:
            return
        within_budget = True
        if dead_m > 0 and now_ns > dead_m:
            within_budget = False
        elif (
            clk["phase"] >= PHASE_TIMEOUT
            and clk.get("end_mono_ns", 0) > 0
            and now_ns > clk["end_mono_ns"]
        ):
            within_budget = False
        wall_ms = max(0, (now_ns - start_m) // 1_000_000) if start_m > 0 else 0

        with self.lock:
            self.realtime_titles_seen.add(title)
            key = aid or f"unknown:{title}"
            if key in self.provisional_realtime:
                return
            ev = {
                "id": key,
                "title_en": title,
                "tab": node["tab"] if node else "unknown",
                "frame": node["frame"] if node else "task",
                "kind": kind,
                "player": player,
                "source": "realtime_log",
                "verified_by_save": False,
                "within_budget": within_budget,
                "host_mono_ns": now_ns,
                "wall_ms": wall_ms,
                "criteria_timestamps": {},
                "workspace_snapshot": ws_snap,
            }
            self.provisional_realtime[key] = ev
            self._append_timeline_locked(ev)
            self._broadcast_locked("advancement_unlocked", ev)
            print(
                f"[judge_d] REALTIME ADVANCEMENT (provisional): {key} [{title}] "
                f"at {wall_ms}ms within_budget={within_budget}",
                flush=True,
            )
            if within_budget:
                self._check_provisional_target_locked(now_ns, clk)

    def record_integrity_violation(self, kind: str, detail: str, now_ns: int) -> None:
        key = f"{kind}:{detail[:80]}"
        clk = self._clock_info(now_ns)
        with self.lock:
            if key in self._integrity_keys:
                return
            self._integrity_keys.add(key)
            ev = {
                "kind": kind,
                "detail": detail[:200],
                "host_mono_ns": now_ns,
                "wall_ms": clk["wall_elapsed_ms"],
            }
            self.integrity_violations.append(ev)
            try:
                with self.integrity_path.open("a", encoding="utf-8") as vf:
                    vf.write(json.dumps(ev, ensure_ascii=False) + "\n")
            except Exception:
                pass
            self._broadcast_locked("integrity_violation", ev)
            print(f"[judge_d] INTEGRITY VIOLATION: {kind} ({detail[:120]})", flush=True)

    def process_log_line(self, line: str, now_ns: int) -> None:
        m = ADV_LOG_RE.search(line)
        if m:
            self.record_realtime_unlock(
                player=m.group("player"),
                kind=m.group("kind"),
                title=m.group("title"),
                now_ns=now_ns,
            )
        om = OVERLOAD_RE.search(line)
        if om:
            self.record_overload(int(om.group(1)), int(om.group(2)), now_ns)
        if not PLAYER_CHAT_RE.search(line):
            for ikind, ire in INTEGRITY_PATTERNS:
                if ire.search(line):
                    self.record_integrity_violation(ikind, line.strip(), now_ns)

    def record_overload(self, behind_ms: int, behind_ticks: int, now_ns: int) -> None:
        clk = self._clock_info(now_ns)
        with self.lock:
            self.overload_count += 1
            oev = {
                "host_mono_ns": now_ns,
                "wall_ms": clk["wall_elapsed_ms"],
                "behind_ms": behind_ms,
                "behind_ticks": behind_ticks,
                "total_overloads": self.overload_count,
            }
            with self.overload_path.open("a", encoding="utf-8") as of:
                of.write(json.dumps(oev) + "\n")
            self._broadcast_locked("server_overload", oev)

    def reconcile_save(
        self, parsed: dict[str, Any], now_ns: int, is_final: bool = False
    ) -> dict[str, Any]:
        """Authoritatively reconcile official Mojang save JSON against provisional realtime forecasts."""
        clk = self._clock_info(now_ns)
        start_u_s = clk["start_utc_ns"] / 1e9 if clk["start_utc_ns"] > 0 else 0.0
        dead_u_s = clk["deadline_utc_ns"] / 1e9 if clk["deadline_utc_ns"] > 0 else 0.0
        end_u_s = clk["end_utc_ns"] / 1e9 if clk["end_utc_ns"] > 0 else 0.0
        # Effective UTC cutoff: earliest of deadline_utc and explicit stop end_utc
        cutoff_u_s = 0.0
        if dead_u_s > 0 and end_u_s > 0:
            cutoff_u_s = min(dead_u_s, end_u_s)
        else:
            cutoff_u_s = dead_u_s or end_u_s

        if self.baseline:
            # A new unlock during rejoin cannot become a zero-time success.
            # Vanilla's UTC completion timestamp has only whole-second precision.
            for aid, info in parsed.get("unlocked", {}).items():
                if aid in self.preexisting or aid in self.provisional_realtime:
                    continue
                ts = info.get("completed_utc_s")
                if not start_u_s or (ts is not None and ts < math.floor(start_u_s)):
                    self.prestart.add(aid)
                    self.record_integrity_violation("resume_unclocked_unlock", aid, now_ns)
        if is_final and self.baseline:
            missing = self.preexisting.intersection(self.nodes).difference(parsed.get("unlocked", {}))
            if missing:
                self.record_integrity_violation(
                    "lost_inherited_progress", ",".join(sorted(missing)), now_ns
                )
        with self.lock:
            parent_stats = self.baseline.get("stats", {})
            self.stats = {k: max(0, v - parent_stats.get(k, 0)) for k, v in parsed["stats"].items()}
            self.partial_criteria = parsed["partial_criteria"]
            if parsed.get("save_file_found"):
                self.has_save_snapshot = True
            if is_final:
                self.finalized = True

            prev_verified_ids = set(self.verified_in_budget.keys()) | set(self.after_deadline.keys())
            new_verified: dict[str, dict[str, Any]] = {}
            new_after_deadline: dict[str, dict[str, Any]] = {}

            for aid, info in (parsed.get("unlocked") or {}).items():
                if aid in self.preexisting or aid in self.prestart:
                    continue
                rt = self.provisional_realtime.get(aid)
                completed_utc_s = info.get("completed_utc_s")

                if rt is not None:
                    # Prefer sub-ms monotonic realtime capture for timing & budget cutoff
                    within_budget = bool(rt["within_budget"])
                    wall_ms = int(rt["wall_ms"])
                    host_ts = int(rt["host_mono_ns"])
                    src = "realtime_log"
                    kind = rt.get("kind", "realtime_log")
                    rt["verified_by_save"] = True
                    rt["criteria_timestamps"] = info["criteria_timestamps"]
                else:
                    # Silent advancement (e.g. root with announce_to_chat=false):
                    # Use ACTUAL completion UTC timestamp from Mojang save, NOT discovery time!
                    src = "authoritative_save"
                    kind = "save_reconciled"
                    host_ts = now_ns
                    if completed_utc_s is not None and start_u_s > 0:
                        wall_ms = max(0, int(round((completed_utc_s - start_u_s) * 1000.0)))
                        # Mojang truncates criteria timestamps to integer seconds -> compare with floor/ceil guard
                        within_budget = (cutoff_u_s <= 0) or (completed_utc_s <= math.ceil(cutoff_u_s))
                    else:
                        wall_ms = clk["wall_elapsed_ms"]
                        within_budget = clk["phase"] < PHASE_TIMEOUT

                entry = {
                    "id": aid,
                    "title_en": info["title_en"],
                    "tab": info["tab"],
                    "frame": info["frame"],
                    "kind": kind,
                    "source": src,
                    "verified_by_save": True,
                    "within_budget": within_budget,
                    "host_mono_ns": host_ts,
                    "wall_ms": wall_ms,
                    "completed_utc_s": completed_utc_s,
                    "criteria_timestamps": info["criteria_timestamps"],
                }
                if within_budget:
                    new_verified[aid] = entry
                else:
                    new_after_deadline[aid] = entry

                if aid not in prev_verified_ids and rt is None:
                    self._append_timeline_locked(entry)
                    self._broadcast_locked("advancement_unlocked", entry)

            # Authoritatively replace verified sets (never retain phantom entries absent from disk!)
            self.verified_in_budget = new_verified
            self.after_deadline = new_after_deadline

            # Mark any provisional realtime entry absent from authoritative save as retracted on final reconcile
            confirmed_all = set(new_verified.keys()) | set(new_after_deadline.keys())
            retracted: list[str] = []
            for aid, rt in self.provisional_realtime.items():
                if aid not in confirmed_all:
                    rt["verified_by_save"] = False
                    if is_final or self.has_save_snapshot:
                        retracted.append(aid)
            self.retracted_unverified = sorted(retracted)

            self._recompute_verified_target_locked(now_ns, clk)
            if not is_final:
                self._check_provisional_target_locked(now_ns, clk)
            elif not self.verified_target_reached and self.target_sentinel_path.exists():
                # Update sentinel cleanly so downstream readers know target was NOT verified by save
                self.target_sentinel_path.write_text(
                    json.dumps(
                        {
                            "target_advancements": self.target_ids,
                            "verified_by_save": False,
                            "retracted_unverified": self.retracted_unverified,
                        },
                        indent=2,
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )

            snap = self._snapshot_locked(now_ns, clk)

        tmp = self.summary_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.summary_path)
        return snap

    def _frontier_locked(self, unlocked_set: set[str]) -> list[str]:
        return sorted(
            aid
            for aid, node in self.nodes.items()
            if aid not in unlocked_set
            and all(p in unlocked_set for p in (node.get("hard_prereqs") or []))
        )

    def _snapshot_locked(self, now_ns: int, clk: dict[str, Any]) -> dict[str, Any]:
        wall_ms = clk["wall_elapsed_ms"]
        play_ticks = int(self.stats.get("play_time_ticks", 0))
        active_play_s = round(play_ticks / 20.0, 2)
        wall_s = round(wall_ms / 1000.0, 2) if wall_ms > 0 else 0.0
        pause_ratio = round(max(0.0, 1.0 - (active_play_s / wall_s)), 4) if wall_s > 0 else None

        # Official canonical score: ALWAYS verified_in_budget once finalized (or whenever save has been read);
        # provisional_realtime is exposed separately so forecasts never pollute official rankings!
        official_unlocked = (
            self.verified_in_budget
            if (self.finalized or self.has_save_snapshot)
            else self.verified_in_budget
        )
        provisional_in_budget = {
            k: v for k, v in self.provisional_realtime.items() if v.get("within_budget", True)
        }
        provisional_union = {**provisional_in_budget, **self.verified_in_budget}

        by_tab: dict[str, int] = {}
        for ev in official_unlocked.values():
            t = ev.get("tab", "unknown")
            by_tab[t] = by_tab.get(t, 0) + 1

        # Official target_reached: strictly verified_target_reached once finalized
        eff_target_reached = (
            self.verified_target_reached
            if self.finalized
            else (self.verified_target_reached or self.provisional_target_reached)
        )

        return {
            "host_mono_ns": now_ns,
            "match_phase": clk["phase_name"],
            "wall_ms": wall_ms,
            "offset_ms": self.offset_ms,
            "cumulative_wall_ms": self.offset_ms + wall_ms,
            "inherited_advancements": self.inherited,
            "parent_attempt_id": self.baseline.get("parent_attempt_id"),
            "budget_ms": clk["budget_ms"],
            "active_play_s": active_play_s,
            "pause_ratio": pause_ratio,
            "finalized": self.finalized,
            # Official verified ranking fields (save-confirmed AND within budget)
            "unlocked_count": len(official_unlocked),
            "verified_count": len(self.verified_in_budget),
            "total_advancements": len(self.nodes),
            "unlocked_by_tab": by_tab,
            "unlocked": official_unlocked,
            "verified_advancements": self.verified_in_budget,
            # Separate provisional realtime forecast & audit fields
            "provisional_count": len(provisional_union),
            "provisional_realtime": self.provisional_realtime,
            "after_deadline_count": len(self.after_deadline),
            "after_deadline": self.after_deadline,
            "retracted_unverified": list(self.retracted_unverified),
            "partial_criteria": self.partial_criteria,
            "stats": self.stats,
            "cumulative_stats": {
                k: v + self.baseline.get("stats", {}).get(k, 0) for k, v in self.stats.items()
            },
            "server_overload_warnings": self.overload_count,
            "integrity_ok": len(self.integrity_violations) == 0,
            "integrity_violations": list(self.integrity_violations),
            "realtime_titles_seen": sorted(self.realtime_titles_seen),
            "target_advancements": self.target_ids,
            "target_reached": eff_target_reached,
            "verified_target_reached": self.verified_target_reached,
            "provisional_target_reached": self.provisional_target_reached,
            "target_reached_event": self.verified_target_event
            if self.finalized
            else (self.verified_target_event or self.provisional_target_event),
        }

    def get_state(self) -> dict[str, Any]:
        now_ns = mono_ns()
        clk = self._clock_info(now_ns)
        with self.lock:
            return self._snapshot_locked(now_ns, clk)

    def get_advancements(self) -> dict[str, Any]:
        now_ns = mono_ns()
        clk = self._clock_info(now_ns)
        with self.lock:
            snap = self._snapshot_locked(now_ns, clk)
            frontier = self._frontier_locked(
                self.preexisting | set(self.verified_in_budget) | set(self.provisional_realtime)
            )
            return {
                "host_mono_ns": now_ns,
                "match_phase": clk["phase_name"],
                "wall_ms": clk["wall_elapsed_ms"],
                "offset_ms": self.offset_ms,
                "inherited_advancements": self.inherited,
                "finalized": self.finalized,
                "unlocked_count": snap["unlocked_count"],
                "verified_count": snap["verified_count"],
                "provisional_count": snap["provisional_count"],
                "total_advancements": len(self.nodes),
                "unlocked": snap["unlocked"],
                "provisional_realtime": snap["provisional_realtime"],
                "after_deadline": snap["after_deadline"],
                "retracted_unverified": snap["retracted_unverified"],
                "partial_criteria": self.partial_criteria,
                "reachable_frontier_count": len(frontier),
                "reachable_frontier": frontier,
                "target_advancements": self.target_ids,
                "target_reached": snap["target_reached"],
                "verified_target_reached": self.verified_target_reached,
                "provisional_target_reached": self.provisional_target_reached,
            }

    def get_timeline(self) -> dict[str, Any]:
        with self.lock:
            return {"count": len(self.timeline), "events": list(self.timeline)}


class UnixHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_UNIX
    allow_reuse_address = True

    def server_bind(self) -> None:
        if os.path.exists(self.server_address):
            os.unlink(self.server_address)
        super().server_bind()
        os.chmod(self.server_address, 0o666)


def make_http_handler(state: JudgeState, stop_flag: dict[str, bool]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, code: int, obj: Any) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path == "/health":
                self._send_json(200, {"ok": True, "ts_ns": mono_ns()})
            elif path == "/state":
                self._send_json(200, state.get_state())
            elif path == "/advancements":
                self._send_json(200, state.get_advancements())
            elif path == "/timeline":
                self._send_json(200, state.get_timeline())
            elif path == "/events":
                self._stream_sse()
            else:
                self._send_json(404, {"error": f"not_found:{path}"})

        def _stream_sse(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            q = state.subscribe()
            try:
                init = state.get_state()
                self.wfile.write(
                    f"event: snapshot\ndata: {json.dumps(init, ensure_ascii=False)}\n\n".encode("utf-8")
                )
                self.wfile.flush()
                while not stop_flag["flag"]:
                    try:
                        ev_type, payload = q.get(timeout=5.0)
                        msg = f"event: {ev_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                state.unsubscribe(q)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="GetHere Zero-Mod Dual-Source Advancement Judge")
    ap.add_argument(
        "--game-dir", required=True, help="Vanilla MC gameDir or dedicated server dir (contains logs/)"
    )
    ap.add_argument("--world-name", default="gethere_run")
    ap.add_argument("--world-dir", default="", help="Optional explicit world save directory")
    ap.add_argument("--player-name", default="GetHereAgent", help="Expected vanilla player name")
    ap.add_argument("--graph", required=True, help="Path to advancement_graph.json")
    ap.add_argument("--out-dir", required=True, help="Telemetry output directory")
    ap.add_argument("--clock", default="", help="Path to unified host-owned clock.shm (read-only)")
    ap.add_argument(
        "--sock", default="", help="Optional read-only control-plane Unix socket (host telemetry ONLY)"
    )
    ap.add_argument(
        "--target-advancements",
        default="",
        help="Comma-separated advancement IDs for early-stop sentinel",
    )
    ap.add_argument(
        "--agent-workspace", default="", help="Optional agent workspace dir for code hash snapshots"
    )
    ap.add_argument("--baseline", type=Path, help="Host-verified, read-only parent segment baseline")
    ap.add_argument("--once", action="store_true", help="Reconcile authoritative JSON once and exit")
    args = ap.parse_args()

    game_dir = Path(args.game_dir)
    world_dir = Path(args.world_dir) if args.world_dir else (game_dir / "saves" / args.world_name)
    log_path = game_dir / "logs" / "latest.log"
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ws_dir = Path(args.agent_workspace) if args.agent_workspace else None
    targets = [x.strip() for x in args.target_advancements.split(",") if x.strip()]

    clk: MatchClock | None = None
    if args.clock and Path(args.clock).exists():
        clk = MatchClock(args.clock, writable=False)

    graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_bytes()) if args.baseline else None
    if args.baseline:
        if not isinstance(baseline, dict):
            raise ValueError("Missing continuation baseline")
        expected = baseline.get("player_uuid")
        if {p.stem for p in (world_dir / "players/data").glob("*.dat")} != {expected}:
            raise ValueError("Continuation player is missing or changed")
        if set(targets).intersection(baseline["completed_ids"]):
            raise ValueError("Target already present in continuation save")
    state = JudgeState(
        graph=graph,
        out_dir=out_dir,
        target_advancements=targets,
        ws_dir=ws_dir,
        player_name=args.player_name,
        clock=clk,
        baseline=baseline,
    )

    if args.once:
        parsed = parse_authoritative_save(world_dir, state.nodes)
        snap = state.reconcile_save(parsed, mono_ns(), is_final=True)
        print(
            f"[judge_d] Final reconciled: verified={snap['verified_count']} stats={snap['stats']}",
            flush=True,
        )
        if clk:
            clk.close()
        return

    stop = {"flag": False}

    def _on_sig(signum: int, _frame: Any) -> None:
        stop["flag"] = True

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)

    srv: UnixHTTPServer | None = None
    if args.sock:
        Path(args.sock).parent.mkdir(parents=True, exist_ok=True)
        srv = UnixHTTPServer(args.sock, make_http_handler(state, stop))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        print(f"[judge_d] Control-plane API listening on unix://{args.sock}", flush=True)

    log_offset = 0
    last_reconcile = 0.0
    print(
        f"[judge_d] Watching {log_path} & {world_dir} targets={targets} clock={args.clock or 'internal'}",
        flush=True,
    )

    while not stop["flag"]:
        if log_path.exists():
            try:
                sz = log_path.stat().st_size
                if sz < log_offset:
                    log_offset = 0
                if sz > log_offset:
                    with log_path.open("r", encoding="utf-8", errors="replace") as f:
                        f.seek(log_offset)
                        chunk = f.read()
                        log_offset = f.tell()
                    for line in chunk.splitlines():
                        state.process_log_line(line, mono_ns())
            except Exception as e:
                print(f"[judge_d] log read warning: {e}", flush=True)

        t_now = time.monotonic()
        if t_now - last_reconcile >= 2.0:
            now_ns = mono_ns()
            for issue in inspect_level_integrity(world_dir):
                state.record_integrity_violation("level_tamper", issue, now_ns)
            parsed = parse_authoritative_save(world_dir, state.nodes)
            state.reconcile_save(parsed, now_ns, is_final=False)
            last_reconcile = t_now

        time.sleep(0.05)

    # Final authoritative reconciliation on clean shutdown (retracts unverified forecasts)
    now_ns = mono_ns()
    for issue in inspect_level_integrity(world_dir):
        state.record_integrity_violation("level_tamper", issue, now_ns)
    parsed = parse_authoritative_save(world_dir, state.nodes)
    snap = state.reconcile_save(parsed, now_ns, is_final=True)
    if srv:
        srv.shutdown()
    if clk:
        clk.close()
    print(
        f"[judge_d] Final summary saved: verified={snap['verified_count']} "
        f"provisional={snap['provisional_count']} retracted={len(snap['retracted_unverified'])} "
        f"after_deadline={snap['after_deadline_count']} verified_target={snap['verified_target_reached']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
