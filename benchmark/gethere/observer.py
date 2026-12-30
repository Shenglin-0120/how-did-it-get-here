#!/usr/bin/env python3
"""
RunObserver: Clean Read-Only Host Control-Plane SDK & CLI for GetHere.
Connects to trusted telemetry/judge.sock (never exposed inside agent sandbox)
with seamless fallback to persisted JSON artifacts after a run stops.

Usage (Python):
    from gethere.observer import RunObserver
    obs = RunObserver("runs/my_run")
    print(obs.state()["unlocked_count"])
    for ev_type, payload in obs.stream_events():
        print(ev_type, payload)

Usage (CLI):
    python3 -m gethere.observer runs/my_run
    python3 -m gethere.observer runs/my_run --watch
"""

from __future__ import annotations

import argparse
import http.client
import json
import socket
import time
from pathlib import Path
from typing import Any, Iterator


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: float = 30.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._sock_path)
        self.sock = s


class RunObserver:
    """Ergonomic read-only observer for a live or finished GetHere evaluation run."""

    def __init__(self, run_dir: str | Path) -> None:
        self.run_dir = Path(run_dir)
        self.telem_dir = self.run_dir / "world_state" / "telemetry"
        self.sock_path = self.telem_dir / "judge.sock"

    def _get_json(self, path: str, timeout: float = 5.0) -> dict[str, Any]:
        conn = _UnixHTTPConnection(str(self.sock_path), timeout=timeout)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            if resp.status != 200:
                raise RuntimeError(f"judge.sock {path} returned HTTP {resp.status}: {raw}")
            return json.loads(raw)
        finally:
            conn.close()

    def is_live(self) -> bool:
        if not self.sock_path.exists():
            return False
        try:
            return bool(self._get_json("/health", timeout=1.5).get("ok"))
        except Exception:
            return False

    def state(self) -> dict[str, Any]:
        """Full live run snapshot (falls back to persisted judge_summary.json after shutdown)."""
        if self.is_live():
            return self._get_json("/state")
        summary_p = self.telem_dir / "judge_summary.json"
        if summary_p.exists():
            return json.loads(summary_p.read_text(encoding="utf-8"))
        raise FileNotFoundError(f"Neither live {self.sock_path} nor {summary_p} found")

    def advancements(self) -> dict[str, Any]:
        """Unlocked advancements, partial criteria progress, and graph hard-prereq frontier."""
        if self.is_live():
            return self._get_json("/advancements")
        st = self.state()
        return {
            "unlocked_count": st.get("unlocked_count", 0),
            "total_advancements": st.get("total_advancements", 0),
            "unlocked": st.get("unlocked") or {},
            "partial_criteria": st.get("partial_criteria") or {},
            "target_advancements": st.get("target_advancements") or [],
            "target_reached": bool(st.get("target_reached", False)),
        }

    def timeline(self) -> list[dict[str, Any]]:
        """Chronological list of advancement unlock events."""
        if self.is_live():
            return self._get_json("/timeline").get("events", [])
        tl_p = self.telem_dir / "advancements_timeline.jsonl"
        if not tl_p.exists():
            return []
        return [
            json.loads(line) for line in tl_p.read_text(encoding="utf-8").splitlines() if line.strip()
        ]

    def stream_events(self, timeout_s: float | None = None) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield (event_type, payload) in real time (<50ms) over judge.sock SSE."""
        deadline = (time.monotonic() + timeout_s) if timeout_s is not None else None
        conn = _UnixHTTPConnection(str(self.sock_path), timeout=10.0)
        try:
            conn.request("GET", "/events", headers={"Accept": "text/event-stream"})
            resp = conn.getresponse()
            if resp.status != 200:
                raise RuntimeError(f"SSE /events failed with HTTP {resp.status}")
            ev_type = "message"
            while True:
                if deadline is not None and time.monotonic() >= deadline:
                    break
                try:
                    raw = resp.readline()
                except socket.timeout:
                    continue
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    ev_type = line[6:].strip()
                elif line.startswith("data:"):
                    yield ev_type, json.loads(line[5:].strip())
                    ev_type = "message"
        finally:
            conn.close()

    def wait_for_target(self, timeout_s: float = 3600.0) -> dict[str, Any] | None:
        """Block until target_reached event arrives or timeout_s expires."""
        for ev_type, payload in self.stream_events(timeout_s=timeout_s):
            if ev_type == "snapshot" and payload.get("target_reached"):
                return payload.get("target_reached_event") or payload
            if ev_type == "target_reached":
                return payload
        return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Inspect or live-watch a GetHere run via judge.sock")
    ap.add_argument("run_dir", help="Path to run directory (e.g. runs/<run_id>)")
    ap.add_argument("--view", choices=["state", "advancements", "timeline"], default="state")
    ap.add_argument("--watch", action="store_true", help="Stream live SSE advancement/target events")
    args = ap.parse_args()

    obs = RunObserver(args.run_dir)
    if args.watch:
        for ev_type, payload in obs.stream_events():
            if ev_type == "snapshot":
                print(
                    f"[snapshot] unlocked={payload.get('unlocked_count')}/{payload.get('total_advancements')} "
                    f"play={payload.get('active_play_s')}s target_reached={payload.get('target_reached')}",
                    flush=True,
                )
            elif ev_type == "advancement_unlocked":
                print(
                    f"[+{payload.get('wall_ms')}ms] UNLOCKED {payload.get('id')} "
                    f"({payload.get('title_en')}) [{payload.get('frame')}] via {payload.get('source')}",
                    flush=True,
                )
            elif ev_type == "target_reached":
                print(
                    f"[+{payload.get('wall_ms')}ms] TARGET REACHED: {payload.get('target_advancements')}",
                    flush=True,
                )
                break
            else:
                print(f"[{ev_type}] {json.dumps(payload, ensure_ascii=False)}", flush=True)
        return

    if args.view == "state":
        data = obs.state()
    elif args.view == "advancements":
        data = obs.advancements()
    else:
        data = obs.timeline()
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
