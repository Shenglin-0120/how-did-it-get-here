#!/usr/bin/env python3
"""
Regression test suite verifying all three P0 benchmark invariants:
  P0-1: Unified MatchClock lifecycle (BOOTING -> READY -> RUNNING -> TIMEOUT -> SETTLING -> FINISHED)
  P0-2: Judge provisional vs. authoritative save reconciliation, retraction of unverified
        realtime events, and actual UTC completion-timestamp deadline cutoffs for silent roots
  P0-3: perf_d strict grading (no falsy `or` fallback to top-5 when steady_motion=0.0,
        no false HEALTHY on 5s@48FPS + 55s@0FPS, P99 frame-time ceiling, verify_rc != 0)
"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "gethere"))

from judge_d import JudgeState  # noqa: E402
from match_clock import (  # noqa: E402
    MatchClock,
    PHASE_BOOTING,
    PHASE_FINISHED,
    PHASE_READY,
    PHASE_RUNNING,
    PHASE_SETTLING,
    PHASE_TIMEOUT,
    STOP_TIMEOUT,
)
from perf_d import grade_run  # noqa: E402

SAMPLE_GRAPH = {
    "nodes": {
        "minecraft:story/root": {
            "id": "minecraft:story/root",
            "tab": "story",
            "title_en": "Minecraft",
            "frame": "task",
            "announce_to_chat": False,
            "hard_prereqs": [],
            "criteria_count": 1,
        },
        "minecraft:story/mine_stone": {
            "id": "minecraft:story/mine_stone",
            "tab": "story",
            "title_en": "Stone Age",
            "frame": "task",
            "announce_to_chat": True,
            "hard_prereqs": [],
            "criteria_count": 1,
        },
        "minecraft:story/smelt_iron": {
            "id": "minecraft:story/smelt_iron",
            "tab": "story",
            "title_en": "Acquire Hardware",
            "frame": "task",
            "announce_to_chat": True,
            "hard_prereqs": [],
            "criteria_count": 1,
        },
    }
}


def _fmt_mc_utc(epoch_s: float) -> str:
    dt = datetime.datetime.fromtimestamp(epoch_s, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S +0000")


class TestP0Invariants(unittest.TestCase):
    def test_p0_1_match_clock_lifecycle_and_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "clock.shm"
            clk = MatchClock(cpath, writable=True, budget_ms=150)
            try:
                st0 = clk.read()
                self.assertEqual(st0["phase"], PHASE_BOOTING)
                self.assertEqual(st0["wall_elapsed_ms"], 0)

                st1 = clk.set_ready("hud_ready")
                self.assertEqual(st1["phase"], PHASE_READY)
                self.assertEqual(st1["wall_elapsed_ms"], 0)

                st2 = clk.start_running("go")
                self.assertEqual(st2["phase"], PHASE_RUNNING)
                self.assertGreater(st2["start_mono_ns"], 0)
                self.assertGreater(st2["deadline_mono_ns"], st2["start_mono_ns"])

                # Wait past 150ms budget -> reader automatically reports TIMEOUT even before host write
                time.sleep(0.20)
                st3 = clk.read()
                self.assertEqual(st3["phase"], PHASE_TIMEOUT)
                self.assertLessEqual(st3["wall_elapsed_ms"], 150)

                clk.freeze_timeout(STOP_TIMEOUT, "expired")
                st4 = clk.set_settling("flush")
                self.assertEqual(st4["phase"], PHASE_SETTLING)
                st5 = clk.set_finished("done")
                self.assertEqual(st5["phase"], PHASE_FINISHED)
            finally:
                clk.close()

    def test_p0_2_judge_retracts_unverified_realtime_and_checks_silent_utc_cutoff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            clk = MatchClock(td_p / "clock.shm", writable=True, budget_ms=10_000)
            try:
                clk.set_ready()
                st_clk = clk.start_running()
                start_m = st_clk["start_mono_ns"]
                start_u_s = st_clk["start_utc_ns"] / 1e9

                js = JudgeState(
                    graph=SAMPLE_GRAPH,
                    out_dir=td_p,
                    target_advancements=["minecraft:story/mine_stone"],
                    ws_dir=None,
                    clock=clk,
                )

                # Case A (exact reviewer repro): realtime log sees Stone Age, but final save does NOT contain it!
                js.record_realtime_unlock(
                    "GetHereAgent", "made the advancement", "Stone Age", start_m + 2_000_000_000
                )
                live = js.get_state()
                self.assertEqual(live["provisional_count"], 1)
                self.assertTrue(live["provisional_target_reached"])
                self.assertEqual(live["verified_count"], 0)
                self.assertFalse(live["verified_target_reached"])

                # Final authoritative save is empty -> Stone Age MUST be retracted!
                empty_save = {
                    "save_file_found": True,
                    "unlocked": {},
                    "partial_criteria": {},
                    "stats": {"play_time_ticks": 200},
                }
                final_snap = js.reconcile_save(empty_save, start_m + 11_000_000_000, is_final=True)
                self.assertEqual(final_snap["unlocked_count"], 0)
                self.assertEqual(final_snap["verified_count"], 0)
                self.assertFalse(final_snap["verified_target_reached"])
                self.assertFalse(final_snap["target_reached"])
                self.assertEqual(final_snap["retracted_unverified"], ["minecraft:story/mine_stone"])

                # Case B: Silent root completed AT start+3s (within 10s budget), discovered during SETTLING at start+15s;
                #         Acquire Hardware completed AT start+13s (AFTER 10s budget deadline!)
                mixed_save = {
                    "save_file_found": True,
                    "unlocked": {
                        "minecraft:story/root": {
                            "id": "minecraft:story/root",
                            "title_en": "Minecraft",
                            "tab": "story",
                            "frame": "task",
                            "criteria_timestamps": {"crafting_table": _fmt_mc_utc(start_u_s + 3.0)},
                            "completed_utc_s": int(start_u_s + 3.0),
                        },
                        "minecraft:story/smelt_iron": {
                            "id": "minecraft:story/smelt_iron",
                            "title_en": "Acquire Hardware",
                            "tab": "story",
                            "frame": "task",
                            "criteria_timestamps": {"iron": _fmt_mc_utc(start_u_s + 13.0)},
                            "completed_utc_s": int(start_u_s + 13.0),
                        },
                    },
                    "partial_criteria": {},
                    "stats": {"play_time_ticks": 200},
                }
                snap2 = js.reconcile_save(mixed_save, start_m + 15_000_000_000, is_final=True)
                self.assertIn("minecraft:story/root", snap2["verified_advancements"])
                self.assertLessEqual(
                    snap2["verified_advancements"]["minecraft:story/root"]["wall_ms"], 4000
                )
                self.assertNotIn("minecraft:story/smelt_iron", snap2["verified_advancements"])
                self.assertIn("minecraft:story/smelt_iron", snap2["after_deadline"])
                self.assertEqual(snap2["unlocked_count"], 1)
            finally:
                clk.close()

    def test_p0_3_perf_d_rejects_zero_motion_and_stall_synthetic_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            telem = Path(td)
            # Exact reviewer synthetic case: 5s at 48 FPS, then 55s at 0 FPS
            cap_lines = []
            for i in range(60):
                fps = 48.0 if i < 5 else 0.0
                p99 = 25.0 if i < 5 else 0.0
                cap_lines.append(
                    json.dumps(
                        {
                            "wall_ms": (i + 1) * 1000,
                            "cap_fps": 60.0,
                            "new_fps": fps,
                            "cap_avg_ms": 0.7,
                            "p50_frame_ms": 20.0 if i < 5 else 0.0,
                            "p99_frame_ms": p99,
                            "low1_fps": 40.0 if i < 5 else 0.0,
                        }
                    )
                )
            (telem / "capture_perf.jsonl").write_text("\n".join(cap_lines) + "\n")
            (telem / "audio_perf.jsonl").write_text(
                "\n".join(json.dumps({"eff_hz": 48000.0, "underruns": 0}) for _ in range(60)) + "\n"
            )
            (telem / "judge_summary.json").write_text(
                json.dumps({"wall_ms": 60000, "stats": {"play_time_ticks": 1200}, "integrity_ok": True})
            )

            # Subtest 1: With verify_report having steady_motion.avg_new_fps == 0.0 -> MUST NOT be HEALTHY!
            vrep = telem / "verify_report.json"
            vrep.write_text(
                json.dumps(
                    {
                        "isolation": {
                            "is_non_root": True,
                            "rootfs_readonly": True,
                            "network_isolated": True,
                            "fb_shm_readonly": True,
                            "audio_shm_readonly": True,
                            "mc_hidden_from_proc": True,
                        },
                        "offline_rust": {"ok": True, "build_s": 0.3},
                        "input_audio_perf": {
                            "hotkey_blocked": True,
                            "mouse_probes_changed": "15/15",
                            "steady_motion": {
                                "avg_new_fps": 0.0,
                                "p50_frame_ms": 0.0,
                                "p99_frame_ms": 0.0,
                                "low1_fps": 0.0,
                            },
                        },
                    }
                )
            )
            rep1 = grade_run(telem, vrep, render_mode="gpu", verify_rc=0)
            self.assertNotEqual(rep1["health_verdict"], "HEALTHY")
            self.assertTrue(any("low_steady_fps:0.0" in r for r in rep1["reasons"]))

            # Subtest 2: Without verify_report (runtime-only 5s@48FPS + 55s@0FPS) -> MUST NOT be HEALTHY!
            rep2 = grade_run(telem, None, render_mode="gpu")
            self.assertNotEqual(rep2["health_verdict"], "HEALTHY")
            self.assertTrue(any("low_active_coverage" in r for r in rep2["reasons"]))

            # Subtest 3: Non-zero verify_rc -> MUST be INVALID!
            rep3 = grade_run(telem, vrep, render_mode="gpu", verify_rc=1)
            self.assertEqual(rep3["health_verdict"], "INVALID")
            self.assertTrue(any("verify_rc:1" in r for r in rep3["reasons"]))

            # Subtest 4: High steady_motion P99 (>120ms on GPU) -> MUST NOT be HEALTHY!
            vrep2 = telem / "verify_high_p99.json"
            vrep2.write_text(
                json.dumps(
                    {
                        "isolation": {
                            "is_non_root": True,
                            "rootfs_readonly": True,
                            "network_isolated": True,
                            "fb_shm_readonly": True,
                            "audio_shm_readonly": True,
                            "mc_hidden_from_proc": True,
                        },
                        "offline_rust": {"ok": True, "build_s": 0.3},
                        "input_audio_perf": {
                            "hotkey_blocked": True,
                            "mouse_probes_changed": "15/15",
                            "steady_motion": {
                                "avg_new_fps": 45.0,
                                "p50_frame_ms": 20.0,
                                "p99_frame_ms": 250.0,
                                "low1_fps": 4.0,
                            },
                        },
                    }
                )
            )
            rep4 = grade_run(telem, vrep2, render_mode="gpu", verify_rc=0)
            self.assertEqual(rep4["health_verdict"], "DEGRADED")
            self.assertTrue(any("high_steady_p99_ms" in r for r in rep4["reasons"]))

    def test_singleplayer_cheat_detection_and_pause_aware_perf(self) -> None:
        """Scheme C: detect singleplayer Open-to-LAN/cheats without chat false positives, and allow legit ESC pauses."""
        with tempfile.TemporaryDirectory() as td:
            telem = Path(td)
            clk = MatchClock(telem / "clock.shm", writable=True, budget_ms=60_000)
            clk.set_ready("hud")
            st = clk.start_running("go")
            t_run = st["start_mono_ns"] + 3_000_000_000

            js = JudgeState(
                graph=SAMPLE_GRAPH, out_dir=telem, target_advancements=[], ws_dir=None, clock=clk
            )
            # Player typing cheat text into chat MUST NOT trigger integrity violation
            js.process_log_line(
                "[Server thread/INFO]: [Not Secure] <GetHereAgent> Started serving on 34567", t_run
            )
            js.process_log_line(
                "[Server thread/INFO]: <GetHereAgent> Local game hosted on port 34567", t_run
            )
            self.assertTrue(js.get_state()["integrity_ok"])

            # Real vanilla Open-to-LAN & gamemode change MUST trigger integrity_ok=False + JSONL audit log
            js.process_log_line("[Render thread/INFO]: Started serving on 39812", t_run)
            js.process_log_line(
                "[Server thread/INFO]: [GetHereAgent: Set own game mode to Creative Mode]", t_run
            )
            s = js.get_state()
            self.assertFalse(s["integrity_ok"])
            kinds = {v["kind"] for v in s["integrity_violations"]}
            self.assertIn("lan_opened", kinds)
            self.assertIn("gamemode_changed", kinds)
            self.assertTrue((telem / "integrity_violations.jsonl").exists())
            clk.close()

            # Legitimate 80% ESC-paused singleplayer run (100s wall, 20s unpaused play -> 400 ticks, 15% active @ 42 FPS)
            telem2 = Path(td) / "paused_run"
            telem2.mkdir()
            cap_lines = []
            for i in range(15):
                cap_lines.append(
                    json.dumps(
                        {
                            "wall_ms": (i + 1) * 1000,
                            "cap_fps": 60.0,
                            "new_fps": 42.0,
                            "cap_avg_ms": 0.9,
                            "p50_frame_ms": 22.0,
                            "p99_frame_ms": 28.0,
                            "low1_fps": 35.0,
                        }
                    )
                )
            for i in range(15, 100):
                cap_lines.append(
                    json.dumps(
                        {
                            "wall_ms": (i + 1) * 1000,
                            "cap_fps": 60.0,
                            "new_fps": 0.0,
                            "cap_avg_ms": 0.8,
                            "p50_frame_ms": 0.0,
                            "p99_frame_ms": 0.0,
                            "low1_fps": 0.0,
                        }
                    )
                )
            (telem2 / "capture_perf.jsonl").write_text("\n".join(cap_lines) + "\n")
            (telem2 / "audio_perf.jsonl").write_text(
                "\n".join(json.dumps({"sec": i, "eff_hz": 48000.0, "underruns": 0}) for i in range(100))
                + "\n"
            )
            (telem2 / "judge_summary.json").write_text(
                json.dumps(
                    {
                        "wall_ms": 100_000,
                        "integrity_ok": True,
                        "stats": {"play_time_ticks": 400},  # 20s active -> pause_ratio = 0.80
                    }
                )
            )
            rep_paused = grade_run(telem2, None, render_mode="gpu")
            self.assertEqual(rep_paused["health_verdict"], "HEALTHY", rep_paused["reasons"])
            self.assertAlmostEqual(rep_paused["server"]["pause_ratio"], 0.80, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
