"""Runtime regressions use fake adapters and local fixtures only."""

import contextlib
import io
import json
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import __main__ as cli
from gethere import match_clock as clock
from gethere import runtime as rt
from gethere import scheduler
from gethere.evidence import Journal, atomic, digest, timeline
from gethere.health import DEFAULTS, passive_issue
from gethere.provenance import Workspace

TARGET = "minecraft:story/smelt_iron"
FINAL = dict(finalized=True, integrity_ok=True, verified_target_reached=True)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_preview_does_not_schedule(self):
        for args in (
            ["run", "--agent", "dsh", "--target", TARGET, "--world", "S01"],
            ["batch", "--jobs", "5"],
        ):
            f = io.StringIO()
            with (
                patch.object(cli, "Trial") as trial,
                patch.object(cli, "preflight") as pre,
                contextlib.redirect_stdout(f),
            ):
                cli.main(args)
            trial.assert_not_called()
            pre.assert_not_called()
            preview = json.loads(f.getvalue())
            self.assertEqual(preview["started"], 0)
            self.assertTrue(preview["first"]["acceptance"])

    def test_cpu_layout_uses_available_ids_and_keeps_slots_disjoint(self):
        allowed = set(range(1, 26, 2))
        control, pairs = rt.cpu_layout(allowed)
        self.assertEqual(control, {25})
        self.assertEqual(pairs, [("1,3,5", "7"), ("9,11,13", "15"), ("17,19,21", "23")])
        self.assertEqual(len(rt.cpu_layout(set(range(64)))[1]), rt.MAX_SLOTS)
        with self.assertRaises(ValueError):
            rt.cpu_layout({0, 1, 2, 3})

    def test_cpu_layout_rejects_overlap_or_unavailable_ids(self):
        spec = {"control": [0], "slots": [{"world": [3, 1], "agent": [2]}]}
        self.assertEqual(rt.cpu_layout(set(range(4)), spec), ({0}, [("3,1", "2")]))
        for ids in ([], [0], [1], [2, 2], [4], [False]):
            spec["slots"][0]["agent"] = ids
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                rt.cpu_layout(set(range(4)), spec)

    def test_slot_lock_restores_affinity_after_error(self):
        allowed = set(range(6))
        with (
            patch.object(rt.os, "sched_getaffinity", create=True, return_value=allowed),
            patch.object(rt.os, "sched_setaffinity", create=True) as pin,
        ):
            with self.assertRaises(ValueError), rt.slots_locked(self.root, [1]):
                self.fail("Unavailable slot entered")
            pin.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "fixture"):
                with rt.slots_locked(self.root, [0]) as pairs:
                    self.assertEqual(pairs[0], ("0,1,2", "3"))
                    pin.assert_called_once_with(0, {4, 5})
                    raise RuntimeError("fixture")
            pin.assert_called_with(0, allowed)

    def test_plan_is_paired(self):
        lines = rt.plan()
        self.assertEqual(len(lines), 180)
        cases = Counter((t["world_id"], t["agent"], t["target"]) for t in lines)
        self.assertEqual(set(cases.values()), {1})
        self.assertEqual(Counter(x["world_id"] for x in lines), {w: 36 for w in rt.WORLDS})
        self.assertEqual(
            rt.target_prompt(TARGET), "Complete the Minecraft advancement “Acquire Hardware”."
        )
        self.assertEqual(cli.budget("3h"), 10800)

    def test_primary_v1_order_and_identity(self):
        manifest = rt.ROOT / "configs/primary_v1.json"
        config = rt.read(manifest)
        trials = rt.plan(manifest)
        self.assertEqual(config["world_manifest_sha256"], rt.FREEZE)
        self.assertEqual(config["world_ids"], sorted(rt.WORLDS))
        self.assertEqual(config["agents"], ["codex", "dsh", "agy"])
        self.assertEqual(len(trials), 180)
        self.assertEqual({t["budget_s"] for t in trials}, {10800})
        self.assertEqual({t["primary_sha256"] for t in trials}, {digest(manifest)})
        self.assertEqual(
            [(t["target"], t["world_id"], t["agent"]) for t in trials],
            [
                (t["id"], w, a)
                for t in config["targets"]
                for w in sorted(rt.WORLDS)
                for a in config["agents"]
            ],
        )
        self.assertEqual(trials[0]["target"], TARGET)
        self.assertEqual(trials[15]["target"], "minecraft:story/lava_bucket")
        for change in ({"schedule": "other"}, {"world_manifest_sha256": "b" * 64}):
            with self.assertRaises(ValueError):
                rt.plan(raw=json.dumps(dict(config, **change)).encode())
        with self.assertRaises(ValueError):
            rt.plan(manifest, ("dsh", "codex", "agy"))

    def test_primary_v2_binds_four_models_to_the_same_sixty_cells(self):
        path = rt.ROOT / "configs/primary_v2.json"
        spec, trials = rt.read(path), rt.plan(path)
        self.assertEqual(spec["agents"], ["codex", "ds1214_cc", "agy", "qwen4_cc"])
        self.assertEqual(len(trials), 240)
        self.assertEqual({t["primary_sha256"] for t in trials}, {digest(path)})
        self.assertEqual(sum(t["budget_s"] for t in trials), 720 * 3600)
        cells = [(t["id"], world) for t in spec["targets"] for world in sorted(rt.WORLDS)]
        for agent in spec["agents"]:
            group = [t for t in trials if t["agent"] == agent]
            self.assertEqual([(t["target"], t["world_id"]) for t in group], cells)
            self.assertEqual(
                {t["expected_model"] for t in group}, {rt.adapters.DEFAULT_MODELS[agent]}
            )
        for bad in (None, {}, dict(spec["models"], codex=""), dict(spec["models"], dsh="extra")):
            with self.assertRaisesRegex(ValueError, "one model ID"):
                rt.plan(raw=json.dumps(dict(spec, models=bad)).encode())

    def test_check_only_requires_local_settings_for_selected_systems(self):
        settings = self.root / "operators.json"
        atomic(settings, {"qwen4_cc": {}, "cpu": {}})
        with (
            patch.object(cli, "validate_templates", return_value=sorted(rt.WORLDS)),
            patch.object(rt.adapters, "preflight", return_value={"ok": True}) as pre,
            patch.object(cli, "show") as show,
        ):
            cli.main(["--settings", str(settings), "check"])
            pre.assert_called_once_with("qwen4_cc", {})
            self.assertEqual(show.call_args.args[0]["plan_cells"], 60)

    def test_primary_requires_explicit_frozen_config(self):
        self.assertTrue(all(t["acceptance"] for t in rt.plan()))
        spec = {"agent": "codex", "target": TARGET, "budget_s": 60, "world_id": "S01"}
        self.assertEqual(rt.Trial(self.root, **spec).status["group"], "acceptance")
        config = self.root / "config.json"
        proposed = rt.read(rt.CANDIDATES)
        atomic(config, dict(proposed, group="primary"))
        with self.assertRaisesRegex(ValueError, "frozen"):
            rt.plan(config)
        atomic(config, dict(proposed, status="frozen"))
        self.assertTrue(rt.plan(config)[0]["acceptance"])
        atomic(config, dict(proposed, status="frozen", group="primary"))
        task = rt.plan(config)[0]
        scored = rt.Trial(self.root, **task)
        self.assertEqual(scored.status["group"], "primary")
        self.assertEqual(scored.status["primary_sha256"], digest(config))
        with self.assertRaises(ValueError):
            rt.Trial(self.root, acceptance=True, **task)
        with self.assertRaises(ValueError):
            rt.Trial(self.root, checkpoint=self.root, **task)

    def test_acceptance_never_scored(self):
        for agent in ("codex", "dsh", "agy"):
            t = rt.Trial(
                self.root, agent=agent, world_id="S01", target=TARGET, budget_s=900, acceptance=True
            )
            self.assertTrue(t.id.startswith("qa_"))
            self.assertFalse(t.status["included"])
            t.logs.mkdir(parents=True)
            t.tel.mkdir(parents=True)
            t.status["model"] = "fixture"
            t.mon = Mock(invalid=None)
            t.mon.stop.return_value = {"samples": 1}
            atomic(t.tel / "judge_summary.json", dict(FINAL, wall_ms=100))
            t.trigger = "TARGET"
            with patch.object(rt, "create_checkpoint", return_value=None):
                result = t.finish()
            self.assertEqual(result["group"], "acceptance")
            self.assertEqual(result["phase"], "SUCCESS")
            self.assertFalse(result["included"])
            self.assertFalse(result["analysis_eligible"])

    def test_no_pilot_world_for_live_agents(self):
        for agent, w in [("dsh", "DEV42"), ("smoke", "S05"), ("agy", "N02")]:
            with self.assertRaises(ValueError):
                rt.validate_world(agent, w)

    def test_early_exit_review_uses_final_bridge_count_and_verdict(self):
        def finish(
            *,
            calls=0,
            reached=False,
            late=None,
            reason=None,
            timeout=False,
            rc=0,
            invalid=None,
            ready=True,
            child=None,
            integrity=True,
        ):
            t = rt.Trial(
                self.root,
                agent="codex",
                world_id="S01",
                target=TARGET,
                budget_s=60,
                primary_sha256="a" * 64,
            )
            t.logs.mkdir(parents=True)
            t.tel.mkdir(parents=True)
            t.zero, t.deadline = 100, 200
            t.j = Journal(t.logs / "events.jsonl", t.zero)
            self.addCleanup(t.j.close)
            t.status.update(model="fixture", calls=1 - calls)  # stale progress snapshot
            t.bridge = Mock(calls=calls, pictures=0)
            t.mon = Mock(invalid=invalid, samples=1)
            t.mon.stop.return_value = {"samples": 1}
            t.adapter = Mock(tools_ready=ready)
            t.adapter.poll.return_value = rc
            t.adapter.events.return_value = []
            if child is not None:
                t.adapter.events.return_value = [
                    {
                        "kind": "turn",
                        "state": "final",
                        "stop_reason": "max-tokens",
                        "host_mono_ns": 140,
                    },
                    {"kind": "exit", "rc": child, "host_mono_ns": 145},
                ]
            atomic(
                t.tel / "judge_summary.json",
                dict(FINAL, verified_target_reached=reached, integrity_ok=integrity),
            )
            with patch.object(rt, "mono_ns", return_value=200 if timeout else 150):
                t.supervise()
            if late:
                t.adapter.events.return_value = [{"kind": late, "host_mono_ns": 149, "reason": reason}]
            with patch.object(rt, "create_checkpoint", return_value=None):
                return t.finish()

        review = finish()
        self.assertEqual(review["phase"], "REVIEW_REQUIRED")
        self.assertEqual(
            (review["status"], review["reason"], review["retryable"]),
            ("INVALID", "zero_console_calls", False),
        )
        self.assertTrue(review["review_needed"])
        self.assertEqual(review["review_reason"], "zero_console_calls")
        self.assertFalse(review["included"])
        self.assertFalse(review["analysis_eligible"])
        self.assertEqual(review["calls"], 0)
        failed = finish(calls=1)
        self.assertEqual(failed["phase"], "AGENT_FAILED")
        self.assertEqual(
            (failed["status"], failed["reason"], failed["retryable"]), ("AGENT_FAILED", None, False)
        )
        self.assertTrue(failed["included"])
        self.assertFalse(failed["review_needed"])
        self.assertEqual(finish(reached=True)["phase"], "SUCCESS")
        self.assertEqual(finish(timeout=True)["phase"], "TIMEOUT")
        no_handshake = finish(timeout=True, ready=False)
        self.assertEqual(no_handshake["phase"], "INVALID_ENV")
        self.assertEqual(no_handshake["reason"], "gethere_mcp_unavailable")
        self.assertFalse(no_handshake["included"])
        self.assertEqual(finish(ready=False)["phase"], "INVALID_ENV")
        self.assertEqual(finish(ready=False, late="service_error")["phase"], "INVALID_SERVICE")
        self.assertEqual(finish(rc=1)["phase"], "INVALID_ENV")
        aborted = finish(rc=1, child=1, calls=149)
        self.assertEqual(aborted["phase"], "INVALID_CLI")
        self.assertEqual(
            (aborted["status"], aborted["reason"], aborted["retryable"]),
            ("INVALID", "max-tokens", True),
        )
        self.assertEqual(aborted["cli_stop_reason"], "max-tokens")
        self.assertFalse(aborted["included"])
        self.assertEqual(finish(rc=1, child=1, ready=False)["phase"], "INVALID_ENV")
        self.assertEqual(finish(rc=1, child=2)["phase"], "INVALID_ENV")
        self.assertEqual(finish(rc=1, child=1, integrity=False)["phase"], "INVALID_PROTOCOL")
        self.assertEqual(finish(rc=1, child=1, late="service_error")["phase"], "INVALID_SERVICE")
        self.assertEqual(finish(rc=1, child=1, late="adapter_error")["phase"], "INVALID_ENV")
        self.assertEqual(finish(rc=1, child=1, late="protocol_error")["phase"], "INVALID_PROTOCOL")
        lost = finish(invalid="container_exited")
        self.assertEqual((lost["phase"], lost["reason"]), ("INVALID_ENV", "container_exited"))
        self.assertEqual(finish(late="adapter_error")["phase"], "INVALID_ENV")
        self.assertEqual(finish(late="protocol_error")["phase"], "INVALID_PROTOCOL")
        for code, retry in (("http_401", False), ("http_502", True)):
            error = finish(late="service_error", reason=code)
            self.assertEqual(error["phase"], "INVALID_SERVICE")
            self.assertEqual(
                (error["status"], error["reason"], error["retryable"]), ("INVALID", code, retry)
            )
            self.assertFalse(error["included"])

    def test_service_and_protocol_before_deadline(self):
        for kind, ts, expected in [
            ("service_error", 199, "INVALID_SERVICE"),
            ("protocol_error", 101, "INVALID_PROTOCOL"),
            ("service_error", 200, None),
            ("service_error", 202, None),
        ]:
            t = rt.Trial(self.root, agent="dsh", target=TARGET, world_id="S01", budget_s=60)
            t.zero, t.deadline = 100, 200
            t.adapter, t.j = Mock(), Mock()
            t.adapter.events.return_value = [
                dict(kind=kind, host_mono_ns=ts),
                dict(kind="response", host_mono_ns=ts + 1),
            ]
            t.events()
            self.assertEqual(t.interrupt_reason, expected)
            self.assertEqual(rt.verdict(t.interrupt_reason or "TARGET", FINAL), expected or "SUCCESS")

    def test_final_verdict_requires_reconciliation(self):
        self.assertEqual(rt.verdict("TARGET", {}), "INVALID_ENV")
        self.assertEqual(rt.verdict("TIMEOUT", dict(FINAL, integrity_ok=False)), "INVALID_PROTOCOL")
        self.assertEqual(
            rt.verdict("TARGET", dict(FINAL, verified_target_reached=False)), "INVALID_ENV"
        )
        self.assertEqual(rt.verdict("TIMEOUT", FINAL), "SUCCESS")
        self.assertEqual(rt.verdict("CANCELLED", FINAL), "CANCELLED")

    def test_stop_race_never_extends_deadline(self):
        c = clock.MatchClock(self.root / "clock", writable=True, budget_ms=5000)
        self.addCleanup(c.close)
        c.set_ready()
        v = c.start_running()
        with patch.object(clock, "mono_ns", return_value=v["deadline_mono_ns"] + 60000000):
            ended = c.freeze_timeout(clock.STOP_TARGET_REACHED)
        self.assertEqual(ended["end_mono_ns"], v["deadline_mono_ns"])

    def test_static_image_is_not_low_capture_rate(self):
        def issue(cap):
            return passive_issue(100, cap, {"ts_ns": 99}, DEFAULTS["reserve_bytes"] + 1, DEFAULTS)

        good = {"ts_ns": 90, "cap_fps": 60, "new_fps": 0}
        self.assertIsNone(issue(good))
        self.assertEqual(issue(dict(good, cap_fps=5)), "low_capture_hz")
        self.assertEqual(issue(dict(good, capture_p99_ms=150)), "slow_capture")
        self.assertEqual(issue({}), "capture_stalled")

    def test_recording_quality(self):
        r = dict(
            ok=True,
            segments=1,
            captured_frames=60,
            audio_samples=48000,
            end_ns=1000000000,
            last_frame_ns=990000000,
            duplicated_frames=5,
        )
        self.assertTrue(rt.recording_complete(r))
        for k in (
            "blank_frames",
            "audio_underruns",
            "source_seq_gaps",
            "audio_missing_samples",
            "dropped_frames",
        ):
            self.assertFalse(rt.recording_complete(dict(r, **{k: 1})))
        self.assertFalse(rt.recording_complete(dict(r, last_frame_ns=50)))

    def test_timeline_offsets_and_version_history(self):
        driver = self.root / "driver"
        tel = self.root / "world_state/telemetry"
        ws = self.root / "workspace"
        for d in (driver, tel, ws):
            d.mkdir(parents=True)
        journal = Journal(driver / "events.jsonl", 1000000000, offset_ms=9000)
        self.addCleanup(journal.close)
        journal.emit("call_start", ns=1100000000)
        w = Workspace(ws, driver, journal)
        f = ws / "tool"
        for i in ("first", "second"):
            f.write_text(i)
            w._capture(Path("tool"), "close_write")
            self.assertEqual((driver / "objects" / digest(f)).read_text(), i)
        (ws / "leak").symlink_to(driver / "events.jsonl")
        w._capture(Path("leak"), "close_write")
        self.assertEqual(w.errors, 1)
        journal.close()
        (tel / "input_audit.jsonl").write_text('{"ts_ns":1050000000}\n')
        atomic(tel / "judge_summary.json", {"verified_advancements": {TARGET: {"wall_ms": 400}}})
        timeline(self.root, 1000000000, 9000)
        rows = [json.loads(line) for line in (driver / "timeline.jsonl").read_text().splitlines()]
        self.assertEqual([r["elapsed_ns"] for r in rows[:3]], [9050000000, 9100000000, 9400000000])
        versions = [r for r in rows if r.get("kind") == "file_version"]
        self.assertEqual(versions[0]["sha256"], versions[1]["previous"])

    def test_atomic_edit_needs_matching_move_and_saved_destination(self):
        import struct

        from gethere.provenance import CLOSE_WRITE, DELETE, MOVED_FROM, MOVED_TO

        def event(name, mask, cookie=0):
            data = name.encode() + b"\0"
            return struct.pack("iIII", 1, mask, cookie, len(data)) + data

        ws = self.root / "workspace"
        ws.mkdir()
        target = ws / "tool"
        target.write_text("before")
        w = Workspace(ws, self.root, Mock())
        w.watches[1] = Path(".")
        w._capture(Path("tool"), "initial")
        temp = ws / "sedTEMP"
        temp.write_text("after")
        temp.replace(target)
        # The close, move-out and move-in may land in different reads.
        w._drain(event(temp.name, CLOSE_WRITE))
        w._drain(event(temp.name, MOVED_FROM, 31))
        w._drain(event(target.name, MOVED_TO, 31))
        w._flush_missing()
        self.assertEqual(w.errors, 0)
        self.assertEqual(w.versions[Path("tool")], digest(target))
        self.assertEqual((w.blobs / digest(target)).read_text(), "after")

        for ending in (
            event(temp.name, DELETE),
            event(temp.name, MOVED_FROM, 32) + event(target.name, MOVED_TO, 33),
            event(temp.name, MOVED_FROM, 34) + event("absent", MOVED_TO, 34),
        ):
            with self.subTest(ending=ending):
                w.j.reset_mock()
                w.j.current_call = 3
                w._drain(event(temp.name, CLOSE_WRITE))
                w.j.current_call = 4
                w._drain(ending)
                w._flush_missing()
                gaps = [c.kwargs for c in w.j.emit.call_args_list if c.args == ("trace_gap",)]
                self.assertIn((temp.name, 3), [(g["path"], g["concurrent_call"]) for g in gaps])

    def test_evidence_corruption(self):
        (self.root / "driver").mkdir()
        status = self.root / "status.json"
        atomic(status, {"phase": "SUCCESS"})
        atomic(self.root / "driver/evidence.json", {"sha256": {"status.json": digest(status)}})
        cli.verify_run(self.root)
        atomic(status, {"phase": "TIMEOUT"})
        with self.assertRaises(ValueError):
            cli.verify_run(self.root)

    def test_inspect_uses_cumulative_time_and_mux_offset(self):
        rec = self.root / "recording"
        rec.mkdir()
        (self.root / "driver").mkdir()
        atomic(self.root / "status.json", dict(offset_ms=9000, elapsed_ms=11000, attempt_id="x"))
        atomic(rec / "metadata.json", dict(fps=60))
        (rec / "index.jsonl").write_text(
            json.dumps(dict(first_frame=0, frame_count=120, video_first_pts_s="0.007", file="part.mkv"))
            + "\n"
        )
        (rec / "frames.csv").write_text("index,segment,match_ns\n60,0,10000000000\n61,0,10016666666\n")
        events = [dict(kind="file_version", elapsed_ns=t) for t in (9900000000, 10001000000)]
        (self.root / "driver/timeline.jsonl").write_text("".join(json.dumps(r) + "\n" for r in events))
        result = cli.inspect_time(self.root, 10000)
        self.assertEqual(result["seek_seconds"], 1.007)
        self.assertEqual(result["latest_observations"]["file_version"], events[0])
        for at in (8900, 11000):
            with self.assertRaises(ValueError):
                cli.inspect_time(self.root, at)

    def test_checkpoint_identity_cannot_be_replaced_in_parent(self):
        cp = self.root / "checkpoint"
        cp.mkdir()
        atomic(self.root / "status.json", dict(checkpoint_sha256="old"))
        atomic(cp / "manifest.json", {})
        with self.assertRaisesRegex(ValueError, "final parent"):
            rt.resume_spec(cp, 60)

    def test_batch_stops_issuing_work_when_storage_low(self):
        checks = self.root / "preflight.json"
        atomic(checks, {"slots": [{}, {}]})
        with (
            patch.object(scheduler, "Trial") as trial,
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**10)),
        ):
            result = cli.batch(
                self.root,
                rt.plan()[:6],
                checks,
                threading.Event(),
                {},
                0,
                cpu_pairs=[("0", "1"), ("2", "3")],
            )
        self.assertTrue(result["halted"])
        trial.assert_not_called()

    def test_batch_retries_preserve_trial_id_and_suspend(self):
        checks = self.root / "preflight.json"
        atomic(checks, {"slots": [{}]})
        cancel = threading.Event()
        specs = rt.plan(agents=["dsh"])[:2]
        with (
            patch.object(scheduler, "Trial") as factory,
            patch.object(cancel, "wait"),
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**12)),
        ):

            def make(*args, **kwargs):
                t = Mock(id=f"ev_{kwargs['attempt']}")
                t.run.return_value = dict(
                    phase="INVALID_SERVICE", included=False, failures=[], recording={"ok": True}
                )
                return t

            factory.side_effect = make
            result = cli.batch(self.root, specs, checks, cancel, {}, 2, cpu_pairs=[("0", "1")])
            self.assertEqual(result["suspended"], ["dsh"])
            self.assertEqual([c.kwargs["attempt"] for c in factory.call_args_list], [1, 2, 3])
            self.assertEqual(len({c.kwargs["trial_id"] for c in factory.call_args_list}), 1)
            self.assertFalse(cancel.is_set())

    def test_batch_review_suspends_only_affected_adapter_without_retry(self):
        checks = self.root / "preflight.json"
        atomic(checks, {"slots": [{}]})
        specs = rt.plan(agents=["codex"])[:2] + rt.plan(agents=["dsh"])[:1]
        common = {"failures": [], "recording": {"ok": True}}
        review, other = Mock(id="ev_review"), Mock(id="ev_other")
        review.run.return_value = dict(
            common, phase="REVIEW_REQUIRED", included=False, review_reason="zero_console_calls"
        )
        other.run.return_value = dict(common, phase="SUCCESS", included=True)
        with (
            patch.object(scheduler, "Trial", side_effect=[review, other]) as factory,
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**12)),
        ):
            summary = cli.batch(
                self.root, specs, checks, threading.Event(), {}, 2, cpu_pairs=[("0", "1")]
            )
        self.assertEqual([c.kwargs["agent"] for c in factory.call_args_list], ["codex", "dsh"])
        self.assertEqual(summary["suspended"], ["codex"])
        self.assertTrue(summary["review_needed"])
        self.assertFalse(summary["halted"])
        path = self.root / summary["batch"] / "attempts.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        self.assertEqual(rows[1]["phase"], "REVIEW_REQUIRED")
        self.assertEqual(rows[2]["phase"], "DEFERRED")
        self.assertEqual(rows[-1]["phase"], "SUCCESS")
        self.assertTrue(rows[1]["review_needed"])
        self.assertEqual(rows[1]["review_reason"], "zero_console_calls")
        self.assertEqual(summary["reviews"][0]["trial_id"], rows[0]["trial_id"])
        self.assertEqual(summary["reviews"][0]["attempt_id"], rows[0]["attempt_id"])


if __name__ == "__main__":
    unittest.main()
