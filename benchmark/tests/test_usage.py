"""No games, accounts or real inference. Use the same events as a live trial."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import __main__ as cli
from gethere.evidence import Journal, digest
from gethere.runtime import Trial, read
from gethere.usage import TokenMeter, normalize, replay


class TokenTests(unittest.TestCase):
    def test_cache_and_reasoning_are_counted_once(self):
        cases = {
            "codex": {
                "input_tokens": 100,
                "output_tokens": 20,
                "cached_input_tokens": 80,
                "reasoning_output_tokens": 7,
            },
            "dsh": {
                "input_tokens": 15,
                "cache_creation_input_tokens": 5,
                "cache_read_input_tokens": 80,
                "output_tokens": 20,
                "thinking_tokens": 7,
            },
            "agy": {
                "input_tokens": 20,
                "cache_read_tokens": 80,
                "output_tokens": 20,
                "thinking_tokens": 7,
                "total_tokens": 40,
            },
        }
        for agent, raw in cases.items():
            with self.subTest(agent=agent):
                tokens = normalize(agent, raw)
                self.assertEqual(tokens["input_tokens"], 100)
                self.assertEqual(tokens["total_tokens"], 120)
                self.assertEqual(tokens["cached_input_tokens"], 80)
                self.assertEqual(tokens["reasoning_output_tokens"], 7)

    def test_interrupted_turn_is_observable_and_replayable(self):
        for agent in ("codex", "custom_plugin"):
            with self.subTest(agent=agent):
                self.check_replay(agent)

    def check_replay(self, agent):
        with tempfile.TemporaryDirectory() as tmp:
            t = Trial(
                Path(tmp),
                agent=agent,
                world_id="S01",
                target="minecraft:story/smelt_iron",
                budget_s=60,
            )
            t.logs.mkdir(parents=True)
            t.zero, t.deadline = 100, 201
            t.j = Journal(t.logs / "events.jsonl", t.zero)
            self.addCleanup(t.j.close)
            t.adapter = Mock()
            t.update(phase="RUNNING", start_ns=100)
            self.assertIsNone(read(t.root / "status.json")["tokens"]["total_tokens"])

            def sample(i, ns):
                return {
                    "kind": "usage",
                    "host_mono_ns": ns,
                    "request_id": i,
                    "usage": {"input_tokens": 100, "output_tokens": 20},
                }

            t.adapter.events.return_value = [
                sample(1, 120),
                sample(1, 121),
                sample(2, 170),
                sample(3, 201),
            ]
            t.events()
            t.update()
            live = read(t.root / "status.json")["tokens"]
            self.assertEqual((live["samples"], live["total_tokens"]), (2, 240))
            self.assertEqual(live["coverage"], "observed")
            t.end_ns = 190
            t.adapter.events.return_value = [sample(4, 190)]
            t.events()
            t.update(phase="SUCCESS", end_ns=t.end_ns, wall_ms=50)
            t.j.close()
            log = t.logs / "events.jsonl"
            original = digest(log)
            entries = list(map(json.loads, log.read_text().splitlines()))
            self.assertEqual([e["elapsed_ns"] for e in entries if e["kind"] == "token_usage"], [20, 70])
            self.assertEqual(replay(t.root)["tokens"], live)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), patch.object(cli, "preflight") as pre:
                cli.main(["usage", str(t.root)])
            pre.assert_not_called()
            self.assertEqual(json.loads(buf.getvalue())["tokens"], live)
            self.assertEqual(digest(log), original)

    def test_plugin_uses_public_counters_without_double_counting(self):
        m = TokenMeter("custom_plugin")
        raw = {"input_tokens": 100, "cached_input_tokens": 90, "output_tokens": 7}
        event = {"request_id": 1, "usage": raw}
        m.observe("request", {"request_id": 1})
        m.observe("request", {"request_id": 2})
        self.assertEqual(m.observe("usage", event)["total_tokens"], 107)
        self.assertIsNone(m.observe("usage", event))
        self.assertEqual(m.summary()["known_gaps"], 1)
        self.assertEqual(m.summary()["coverage"], "partial")
        m.observe("usage", dict(event, request_id=2))
        m.observe("usage_summary", {"usage": {"input_tokens": 200, "output_tokens": 14}})
        self.assertEqual(m.summary()["coverage"], "reconciled")
        self.assertEqual(m.summary()["total_tokens"], 214)
        m.observe("usage", dict(event, usage=dict(raw, output_tokens=8)))
        self.assertEqual(m.summary()["coverage"], "mismatch")

    def test_no_double_count_or_silent_conflicts(self):
        for a in ("agy", "codex"):
            m = TokenMeter(a)
            raw = {"input_tokens": 200, "output_tokens": 20}
            state = "result" if a == "agy" else "end"
            summary = {"state": state, "usage": {"input_tokens": 400, "output_tokens": 40}}
            # Stderr and stdout can be drained in either order.
            m.observe("turn", summary)
            self.assertEqual(m.summary()["coverage"], "summary_only")
            for i in (1, 1, 2):
                if a == "agy":
                    m.observe("turn", {"state": "step_update", "step_index": i, "usage": raw})
                else:
                    m.observe("usage", {"request_id": i, "usage": raw})
            self.assertEqual(m.summary()["coverage"], "reconciled")
            self.assertEqual(m.summary()["total_tokens"], 440)
            m.observe("turn", {"state": state, "usage": raw})
            self.assertEqual(m.summary()["coverage"], "mismatch")
            self.assertEqual(m.summary()["total_tokens"], 440)

    def test_partial_and_missing_are_not_zero(self):
        dsh = TokenMeter("dsh")
        for i in (1, 2):
            dsh.observe("request", {"request_id": i})
        dsh.observe("response", {"request_id": 1, "complete": False, "usage": {"input_tokens": 11}})
        self.assertEqual(dsh.summary()["coverage"], "missing")
        self.assertIsNone(dsh.summary()["total_tokens"])
        for _ in range(2):
            dsh.observe(
                "response",
                {"request_id": 2, "complete": True, "usage": {"input_tokens": 100, "output_tokens": 3}},
            )
        result = dsh.summary()
        self.assertEqual(result["coverage"], "partial")
        self.assertEqual((result["samples"], result["known_gaps"], result["total_tokens"]), (1, 1, 103))
        self.assertIsNone(result["cached_input_tokens"])
        self.assertIsNone(result["reasoning_output_tokens"])
        for bad in (True, -1, 1.5, "10", None):
            self.assertIsNone(normalize("agy", {"input_tokens": bad, "output_tokens": 50}))

    def test_agy_diagnostic_responses_are_not_billable_rows(self):
        m = TokenMeter("agy")
        for _ in range(2):
            m.observe("response", {"source": "generation_log"})
        m.observe(
            "turn",
            {
                "state": "step_update",
                "step_index": 1,
                "usage": {"input_tokens": 20, "output_tokens": 5},
            },
        )
        self.assertEqual(m.summary()["coverage"], "partial")
        self.assertEqual(m.summary()["known_gaps"], 1)
        self.assertEqual(m.summary()["total_tokens"], 25)
