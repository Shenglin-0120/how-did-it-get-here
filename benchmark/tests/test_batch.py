"""Offline checks for independent queues, service retries, and the last dispatch."""

import argparse
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import __main__ as cli
from gethere import scheduler
from gethere.evidence import atomic


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checks = self.root / "preflight.json"
        self.config = self.root / "primary.json"
        self.agents = ["codex", "dsh", "agy"]
        spec = cli.read(cli.CANDIDATES)
        spec.update(group="primary", status="frozen", schedule="per_agent", agents=self.agents)
        atomic(self.config, spec)
        self.specs = cli.plan(self.config)
        self.stop = cli.cutoff("2026-12-30T08:00:00+08:00")
        self.cancel = threading.Event()

    def simulate(self, run, agents=3, continuation=None, workers=None, retries=2):
        workers = workers or self.agents[:agents]
        agents = len(workers)
        atomic(self.checks, {"slots": [{}] * agents})
        tasks = [s for s in self.specs if s["agent"] in workers]

        def make(base, **kw):
            def finish():
                phase = run(kw)
                if isinstance(phase, dict):
                    return phase
                return dict(
                    phase=phase, included=phase == "SUCCESS", failures=[], recording={"ok": True}
                )

            return Mock(id=f"{kw['trial_id']}-{kw['attempt']}", run=finish)

        with (
            patch.object(scheduler, "Trial", side_effect=make),
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**12)),
            patch.object(self.cancel, "wait"),
            patch.object(scheduler, "time", Mock(time=lambda: self.now)),
        ):
            self.now = self.stop.timestamp() - 1
            summary = cli.batch(
                self.root,
                tasks,
                self.checks,
                self.cancel,
                {},
                retries,
                cpu_pairs=[(str(i), str(i + agents)) for i in range(agents)],
                schedule="per_agent",
                workers=workers,
                start_before=self.stop,
                continuation=continuation,
            )
        path = self.root / summary["batch"]
        self.assertEqual(cli.read(path / "summary.json"), summary)
        events = [json.loads(s) for s in (path / "attempts.jsonl").read_text().splitlines()]
        return summary, events

    def test_five_slots_share_each_agent_queue_without_repeating_tasks(self):
        for workers in (["dsh"] * 5, ["codex"] * 3 + ["dsh"] * 2):
            barrier = threading.Barrier(5)
            first = [True] * 5

            def run(t):
                slot = t["slot"]
                self.assertEqual(t["agent"], workers[slot])
                if first[slot]:
                    first[slot] = False
                    barrier.wait(4)
                return "SUCCESS"

            summary, rows = self.simulate(run, workers=workers)
            starts = [r for r in rows if r["phase"] == "PREPARE"]
            expected = [
                (s["agent"], s["target"], s["world_id"]) for s in self.specs if s["agent"] in workers
            ]
            self.assertCountEqual([(r["agent"], r["target"], r["world_id"]) for r in starts], expected)
            self.assertEqual(len(set(r["trial_id"] for r in starts)), len(expected))
            self.assertEqual(summary["outcomes"], {"SUCCESS": len(expected)})
            self.assertFalse(any(first))

    def test_non_transient_errors_suspend_one_agent_without_replaying(self):
        for code in ("http_400", "http_401", "authentication", "configuration", "http_422"):

            def run(t):
                if t["agent"] == "codex":
                    return "SUCCESS"
                return dict(
                    phase="INVALID_SERVICE",
                    reason=code,
                    included=False,
                    failures=[],
                    recording={"ok": True},
                )

            summary, rows = self.simulate(run, agents=2)
            self.assertEqual(summary["suspended"], ["dsh"])
            self.assertEqual(summary["outcomes"], {"INVALID_SERVICE": 1, "SUCCESS": 60})
            self.assertFalse(next(r for r in rows if r["phase"] == "INVALID_SERVICE")["retryable"])

    def test_transient_error_retries_the_same_task(self):
        for reason in ("http_429", "http_502", "stream_incomplete"):

            def run(t):
                if t["attempt"] == 1:
                    return dict(
                        phase="INVALID_SERVICE",
                        reason=reason,
                        included=False,
                        failures=[],
                        recording={"ok": True},
                    )
                return "SUCCESS"

            summary, rows = self.simulate(run, agents=1)
            self.assertEqual(summary["outcomes"], {"INVALID_SERVICE": 60, "SUCCESS": 60})
            self.assertEqual(rows[0]["trial_id"], rows[2]["trial_id"])
            self.assertTrue(rows[1]["retryable"])

    def test_cancelled_resumes_with_zero_retries_and_exhaustion_is_per_trial(self):
        parent = self.root / "batch_0123456789abcd"
        parent.mkdir()
        tasks = [dict(s, trial_id=str(i)) for i, s in enumerate(self.specs) if s["agent"] == "dsh"]
        atomic(parent / "plan.json", dict(trials=tasks, retries=0, slot_agents=["dsh"]))
        atomic(parent / "summary.json", dict(batch=parent.name, review_needed=False))
        with (parent / "attempts.jsonl").open("w") as f:
            for i, phase in enumerate(("INVALID_SERVICE", "CANCELLED", "INVALID_ENV")):
                run = self.root / "runs" / f"ev_{i:014x}"
                (run / "driver").mkdir(parents=True)
                task = dict(tasks[i], attempt=1, attempt_id=run.name)
                end = dict(task, phase=phase, included=False)
                atomic(run / "status.json", dict(end, group="primary"))
                atomic(
                    run / "driver/evidence.json",
                    {"sha256": {"status.json": cli.digest(run / "status.json")}},
                )
                print(json.dumps(dict(task, phase="PREPARE")), file=f)
                print(json.dumps(end), file=f)
        summary, rows = self.simulate(
            lambda _: "SUCCESS", workers=["dsh"], continuation=parent.name, retries=0
        )
        self.assertEqual(summary["suspended"], [])
        plan = cli.read(self.root / summary["batch"] / "plan.json")
        self.assertEqual(plan["exhausted_trials"], [tasks[0]["trial_id"]])
        self.assertEqual(plan["trials"], tasks[1:])
        self.assertEqual(summary["outcomes"], {"SUCCESS": 59})
        self.assertEqual([r["attempt"] for r in rows if r["phase"] == "PREPARE"][:3], [2, 2, 1])

    def test_worker_preview_filters_the_manifest_without_multiplying_scores(self):
        args = ["batch", "--config", str(self.config), "--workers"]
        with patch.object(cli, "show") as show, patch.object(cli, "preflight") as pre:
            cli.main(args + ["dsh"] * 5)
            preview = show.call_args.args[0]
            self.assertEqual((preview["count"], preview["jobs"]), (60, 5))
            self.assertEqual(preview["slot_agents"], ["dsh"] * 5)
            for workers in (["dsh"] * 6, ["bad"], ["dsh", "--jobs", "2"]):
                with self.assertRaises(ValueError):
                    cli.main(args + workers)
            pre.assert_not_called()

    def test_exhausted_continuation_never_starts_preflight(self):
        name = "batch_123456789abcde"
        parent = self.root / name
        parent.mkdir()
        task = dict(self.specs[0], trial_id="a")
        atomic(
            parent / "plan.json",
            dict(
                trials=[task],
                slot_agents=self.agents,
                retries=0,
                attempts_before={"a": 1},
                errors_before={"a": 1},
            ),
        )
        atomic(parent / "summary.json", dict(batch=name, review_needed=False))
        (parent / "attempts.jsonl").touch()
        args = [
            "--base",
            str(self.root),
            "batch",
            "--config",
            str(self.config),
            "--jobs",
            "3",
            "--retries",
            "0",
            "--continue-batch",
            name,
        ]
        with (
            patch.object(cli, "show") as show,
            patch.object(cli, "slots_locked"),
            patch.object(cli.os, "geteuid", return_value=0),
            patch.object(cli.signal, "signal"),
            patch.object(cli, "preflight", side_effect=AssertionError("unexpected preflight")),
            patch.object(cli, "validate_templates", side_effect=AssertionError("unexpected template")),
        ):
            cli.main(args)
            self.assertEqual(show.call_args.args[0]["count"], 0)
            cli.main([*args, "--execute"])
            self.assertEqual(show.call_args.args[0]["reason"], "retry_budget")
            self.assertEqual(show.call_args.args[0]["started"], 0)

    def test_fast_agent_advances_without_waiting_for_other_lanes(self):
        started = threading.Barrier(3)
        advanced = threading.Event()
        seen = {a: [] for a in self.agents}

        def run(task):
            a = task["agent"]
            self.assertEqual(a, self.agents[task["slot"]])
            self.assertEqual(task["cpu_pair"], (str(task["slot"]), str(task["slot"] + 3)))
            seen[a].append((task["target"], task["world_id"]))
            if len(seen[a]) == 1:
                started.wait(timeout=4)
                if a != "codex":
                    self.assertTrue(advanced.wait(4))
            elif a == "codex":
                advanced.set()
            return "SUCCESS"

        summary, _ = self.simulate(run)
        self.assertEqual(summary["unqueued"], 0)
        spec = cli.read(self.config)
        expected = [(t["id"], w) for t in spec["targets"] for w in spec["world_ids"]]
        for tasks in seen.values():
            self.assertEqual(tasks, expected)
        plan = cli.read(self.root / summary["batch"] / "plan.json")
        self.assertEqual(plan["slot_agents"], self.agents)
        self.assertEqual(plan["start_before"], self.stop.isoformat())

    def test_service_failure_only_suspends_its_own_lane(self):
        summary, events = self.simulate(
            lambda t: "INVALID_SERVICE" if t["agent"] == "dsh" else "SUCCESS"
        )
        self.assertEqual(summary["suspended"], ["dsh"])
        self.assertEqual(summary["unstarted_by_agent"], {"dsh": 59})
        retries = [r for r in events if r["agent"] == "dsh" and r["phase"] == "PREPARE"]
        self.assertEqual([r["attempt"] for r in retries], [1, 2, 3])
        self.assertEqual(len({r["trial_id"] for r in retries}), 1)
        self.assertEqual(sum(r["phase"] == "SUCCESS" for r in events), 120)

    def test_cli_exit_retries_locally_but_real_faults_halt(self):
        def run(t):
            if t["agent"] == "dsh":
                return "INVALID_SERVICE" if t["attempt"] == 2 else "INVALID_CLI"
            return "SUCCESS"

        summary, events = self.simulate(run)
        self.assertFalse(summary["halted"])
        self.assertEqual(summary["suspended"], ["dsh"])
        self.assertEqual(sum(r["phase"] == "SUCCESS" for r in events), 120)
        for phase, failures, ok in [
            ("INVALID_ENV", [], True),
            ("INVALID_PROTOCOL", [], True),
            ("INVALID_CLI", ["archive:OSError"], True),
            ("INVALID_CLI", [], False),
        ]:
            result = {"phase": phase, "failures": failures, "included": False, "recording": {"ok": ok}}
            summary, events = self.simulate(lambda t, outcome=result: outcome, agents=1)
            self.assertTrue(summary["halted"])
            self.assertEqual(len(events), 2)

    def test_continue_keeps_slots_and_attempts_and_skips_valid_failures(self):
        parent = self.root / "batch_123456789abcde"
        parent.mkdir()
        table = [dict(t, trial_id=str(i)) for i, t in enumerate(self.specs)]
        atomic(parent / "plan.json", {"trials": table, "retries": 2, "slot_agents": self.agents})
        atomic(parent / "summary.json", {"batch": parent.name, "review_needed": False})
        ledger = parent / "attempts.jsonl"
        with ledger.open("w") as f:
            for i, phase in enumerate(("SUCCESS", "INVALID_ENV", "AGENT_FAILED")):
                aid = f"ev_{i:014x}"
                run = self.root / "runs" / aid
                (run / "driver").mkdir(parents=True)
                task = dict(table[i], attempt=1, attempt_id=aid)
                row = dict(task, phase=phase, included=phase != "INVALID_ENV")
                atomic(run / "status.json", dict(row, group="primary"))
                atomic(
                    run / "driver/evidence.json",
                    {"sha256": {"status.json": cli.digest(run / "status.json")}},
                )
                print(json.dumps(dict(task, phase="PREPARE")), file=f)
                print(json.dumps(row), file=f)

        def simulate_result(t):
            self.assertEqual(t["agent"], self.agents[t["slot"]])
            return "INVALID_CLI" if t["agent"] == "dsh" else "SUCCESS"

        summary, events = self.simulate(simulate_result, continuation=parent.name)
        starts = [e for e in events if e["phase"] == "PREPARE"]
        self.assertFalse(any(e["trial_id"] in ("0", "2") for e in starts))
        self.assertEqual([e["attempt"] for e in starts if e["trial_id"] == "1"], [2, 3, 4])
        self.assertEqual(summary["suspended"], ["dsh"])
        self.assertFalse(summary["halted"])
        self.assertEqual(sum(e["phase"] == "SUCCESS" for e in events), 118)
        with self.assertRaisesRegex(ValueError, "Already continued"):
            self.simulate(simulate_result, continuation=parent.name)

    def test_cutoff_allows_finish_but_no_next_task_or_retry(self):
        for phase in ("SUCCESS", "INVALID_SERVICE"):

            def run(task, phase=phase):
                self.now = self.stop.timestamp()
                self.assertFalse(task["cancel"].is_set())
                return phase

            with self.subTest(phase=phase):
                summary, events = self.simulate(run, agents=1)
                self.assertEqual([r["phase"] for r in events], ["PREPARE", phase, "DEFERRED"])
                self.assertEqual(events[-1]["reason"], "start_before")
                self.assertEqual(summary["unqueued"], 59)
                self.assertTrue(summary["cutoff_reached"])
                self.assertFalse(summary["cancelled"])

    def test_cli_preview_and_expired_execution_do_not_start_preflight(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            cli.cutoff("2026-12-30T08:00:00")
        args = ["batch", "--config", str(self.config), "--start-before", "2000-01-01T08:00:00+08:00"]
        with patch.object(cli, "preflight") as pre, patch.object(cli, "show") as show:
            with self.assertRaisesRegex(ValueError, "one job per agent"):
                cli.main(args)
            args.extend(["--jobs", "3"])
            cli.main(args)
            self.assertEqual(show.call_args.args[0]["schedule"], "per_agent")
            cli.main([*args, "--execute"])
            self.assertEqual(show.call_args.args[0]["reason"], "start_before")
            pre.assert_not_called()


if __name__ == "__main__":
    unittest.main()
