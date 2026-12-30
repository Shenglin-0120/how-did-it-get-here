"""Offline continuation tests. No game, CLI or frozen world is accessed."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import runtime
from gethere.checkpoints import create_checkpoint, restore_checkpoint, verify_checkpoint
from gethere.judge_d import JudgeState, parse_authoritative_save, workspace_digest
from gethere.match_clock import MatchClock, mono_ns

ROOT = Path(__file__).resolve().parents[1]
PLAYER = "ad633c69-11fa-304f-98a6-01728102375d"
STONE = "minecraft:story/mine_stone"
IRON = "minecraft:story/smelt_iron"
LATE = "minecraft:story/upgrade_tools"
GRAPH = json.loads((ROOT / "data/advancement_graph_26.4.1.json").read_text())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())


class TestCheckpoints(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.src = self.tmp / "parent"
        self.checkpoint = self.src / "checkpoint"
        self.child = self.tmp / "child"
        self.world = self.src / "world_state/dedicated_server/world"
        self.work = self.src / "agent_workspace"
        self.game = self.src / "world_state/game"
        write(self.world / "level.dat", b"example")
        write(self.world / "session.lock", b"stale")
        write(self.world / "players/data" / (PLAYER + ".dat"), b"position")
        write(self.world / "dimensions/minecraft/the_nether/region/a.mca", b"nether")
        self.progress = {
            STONE: {"done": True},
            LATE: {"done": True},
            IRON: {"done": False},
            "minecraft:recipes/example": {"done": True},
        }
        self.advances = Path("players/advancements") / (PLAYER + ".json")
        write(self.world / self.advances, self.progress)
        write(self.game / "options.txt", b"key_key.jump:key.mouse.middle")
        write(self.game / "debug-profile.json", {"visible": True})
        write(self.game / "servers.dat", b"do not share")
        write(self.work / "scripts" / "mine", b"print(1)")
        (self.work / "scripts/mine").chmod(0o755)
        (self.work / "empty").mkdir()
        self.info = {
            "finalized": True,
            "integrity_ok": True,
            "wall_ms": 10800000,
            "target_advancements": [IRON],
            "stats": {"deaths": 2},
            "verified_advancements": {STONE: {"wall_ms": 12345, "source": "realtime_log"}},
        }
        self.summary = self.src / "world_state/telemetry/judge_summary.json"
        write(self.summary, self.info)

    def export(self):
        return create_checkpoint(self.src, self.checkpoint, metadata={})

    def test_custom_seed_continuation_uses_saved_world_without_templates(self):
        status = {
            "trial_id": "local-trial",
            "world_id": "seed:-123",
            "agent": "codex",
            "model": "fixture",
            "phase": "TIMEOUT",
        }
        write(self.src / "status.json", status)
        manifest = self.export()
        status["checkpoint_sha256"] = (self.checkpoint / "manifest.sha256").read_text().strip()
        write(self.src / "status.json", status)

        adapter = Mock(spec=runtime.adapters.Adapter, model=status["model"])
        with (
            patch.object(
                runtime, "environment", return_value={"recording": runtime.recording_profile("libx264")}
            ),
            patch.object(runtime.adapters, "create_adapter", return_value=adapter),
            patch.object(runtime, "validate_templates", side_effect=AssertionError("frozen worlds")),
            patch.object(subprocess, "Popen", side_effect=AssertionError("external process")),
        ):
            spec = runtime.resume_spec(self.checkpoint, 7200)
            self.assertEqual(spec["world_id"], "seed:-123")
            trial = runtime.Trial(self.tmp, **spec)
            trial.prepare()

        self.assertEqual(trial.status["group"], "continuation")
        self.assertFalse(trial.status["included"])
        self.assertEqual(trial.status["offset_ms"], self.info["wall_ms"])
        self.assertEqual(trial.seed, trial.root / "resume/world")
        self.assertEqual(runtime.read(trial.seed / self.advances), self.progress)
        self.assertEqual(runtime.read(trial.resume / "baseline.json"), manifest["baseline"])
        self.assertEqual((trial.root / "agent_workspace/scripts/mine").read_bytes(), b"print(1)")
        self.assertEqual(trial.status["resume_mode"], "fresh")
        adapter.prepare.assert_called_once_with()
        adapter.start.assert_not_called()

    def test_historical_export_roundtrip_including_workspace_and_client(self):
        write(
            self.src / "status.json",
            {
                "harness": "agy 1.6.4",
                "model": "gemini-4-neon-medium",
                "seed_id": "S01",
                "phase": "TIMEOUT",
            },
        )
        manifest = self.export()
        self.assertEqual(manifest["metadata"]["agent"], "agy")
        self.assertEqual(manifest["metadata"]["world_id"], "S01")
        digest = (self.checkpoint / "manifest.sha256").read_text().strip()
        self.assertEqual(verify_checkpoint(self.checkpoint, expected_sha256=digest), manifest)
        self.assertEqual(manifest["metadata"]["elapsed_ms"], 10800000)
        self.assertEqual(manifest["baseline"]["player_uuid"], PLAYER)
        self.assertEqual(manifest["baseline"]["completed_ids"], sorted((STONE, LATE)))
        self.assertEqual(restore_checkpoint(self.checkpoint, self.child), manifest)
        restored = self.child / "resume"
        self.assertEqual(
            (restored / "world/players/data" / (PLAYER + ".dat")).read_bytes(), b"position"
        )
        self.assertEqual(
            (restored / "world/dimensions/minecraft/the_nether/region/a.mca").read_bytes(), b"nether"
        )
        self.assertEqual((restored / "game/options.txt").read_bytes(), b"key_key.jump:key.mouse.middle")
        self.assertTrue((restored / "game/debug-profile.json").is_file())
        self.assertFalse((restored / "world/session.lock").exists())
        self.assertFalse((restored / "game/servers.dat").exists())
        workspace = self.child / "agent_workspace"
        self.assertTrue((workspace / "empty").is_dir())
        self.assertTrue((workspace / "scripts/mine").stat().st_mode & 0o100)
        (workspace / "scripts/mine").write_text("changed")
        self.assertEqual((self.work / "scripts/mine").read_bytes(), b"print(1)")
        self.assertFalse((workspace / "baseline.json").exists())
        with self.assertRaises(ValueError):
            restore_checkpoint(self.checkpoint, self.child)
        with self.assertRaises(ValueError):
            restore_checkpoint(self.checkpoint, self.src)
        with self.assertRaisesRegex(ValueError, "native CLI"):
            restore_checkpoint(self.checkpoint, self.tmp / "full", mode="full")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.export()

    def test_inherited_progress_excluded_and_chained_offsets(self):
        baseline = self.export()["baseline"]
        restore_checkpoint(self.checkpoint, self.child)
        state = self.child / "world_state"
        shutil.copytree(self.child / "resume/world", state / "dedicated_server/world")
        shutil.copytree(self.child / "resume/game", state / "game")
        out = state / "telemetry"
        out.mkdir()
        w = state / "dedicated_server/world"
        judge = JudgeState(GRAPH, out, [IRON], None, baseline=baseline)
        judge.record_realtime_unlock("GetHereAgent", "made the advancement", "Stone Age", mono_ns())
        parsed = parse_authoritative_save(w, GRAPH["nodes"])
        snap = judge.reconcile_save(parsed, mono_ns())
        self.assertFalse(snap["target_reached"])
        self.assertEqual(snap["provisional_count"], 0)
        self.assertEqual(judge.get_timeline()["count"], 0)
        self.assertEqual(snap["inherited_advancements"][STONE]["elapsed_ms"], 12345)
        self.assertNotIn(LATE, snap["inherited_advancements"])
        self.assertNotIn(STONE, judge.get_advancements()["reachable_frontier"])
        self.assertFalse((out / "target_reached.json").exists())
        self.progress[IRON]["done"] = True
        write(w / self.advances, self.progress)
        parsed = parse_authoritative_save(w, GRAPH["nodes"])
        parsed["stats"]["deaths"] = 5
        judge.record_realtime_unlock(
            "GetHereAgent", "made the advancement", "Acquire Hardware", mono_ns()
        )
        self.assertTrue((out / "target_reached.json").is_file())
        snap = judge.reconcile_save(parsed, mono_ns(), is_final=True)
        self.assertEqual(set(snap["verified_advancements"]), {IRON})
        self.assertTrue(snap["verified_target_reached"])
        self.assertEqual(snap["stats"]["deaths"], 3)
        self.assertEqual(snap["cumulative_stats"]["deaths"], 5)
        self.assertEqual(snap["cumulative_wall_ms"], snap["wall_ms"] + 10800000)
        meta = {"elapsed_ms": snap["cumulative_wall_ms"], "attempt_id": "child"}
        child = create_checkpoint(self.child, self.child / "checkpoint", metadata=meta)
        self.assertEqual(child["baseline"]["stats"]["deaths"], 5)
        self.assertEqual(child["baseline"]["offset_ms"], snap["cumulative_wall_ms"])
        retained = child["baseline"]["inherited_advancements"]
        self.assertEqual(retained[STONE]["elapsed_ms"], 12345)
        self.assertEqual(
            retained[IRON]["elapsed_ms"], 10800000 + snap["verified_advancements"][IRON]["wall_ms"]
        )
        self.assertEqual(retained[IRON]["attempt_id"], "child")

    def test_cli_once_and_player_guard(self):
        self.export()
        self.child.mkdir()
        restore_checkpoint(self.checkpoint, self.child)
        out = self.tmp / "judge"
        resume = self.child / "resume"
        args = [
            sys.executable,
            "-B",
            str(ROOT / "gethere/judge_d.py"),
            "--once",
            "--game-dir",
            str(self.tmp),
            "--world-dir",
            str(resume / "world"),
            "--out-dir",
            str(out),
            "--baseline",
            str(resume / "baseline.json"),
            "--graph",
            str(ROOT / "data/advancement_graph_26.4.1.json"),
            "--target-advancements",
            IRON,
        ]
        subprocess.run(args, capture_output=True, check=True)
        self.assertEqual(json.loads((out / "judge_summary.json").read_text())["verified_count"], 0)
        wrong_goal = subprocess.run(args[:-1] + [STONE], capture_output=True)
        self.assertIn(b"Target already present", wrong_goal.stderr)
        (resume / "world/players/data" / (PLAYER + ".dat")).unlink()
        self.assertIn(b"missing or changed", subprocess.run(args, capture_output=True).stderr)

    def test_unsafe_and_incomplete_sources(self):
        (self.work / "link").symlink_to(self.tmp)
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.checkpoint.exists())
        (self.work / "link").unlink()
        (self.work / "linked").hardlink_to(self.summary)
        with self.assertRaises(ValueError):
            self.export()
        (self.work / "linked").unlink()
        with self.assertRaises(ValueError):
            create_checkpoint(self.src, self.work / "cp", metadata={})
        with self.assertRaisesRegex(ValueError, "cumulative"):
            create_checkpoint(self.src, self.checkpoint, metadata={"elapsed_ms": 12})
        write(self.summary, dict(self.info, finalized=False))
        with self.assertRaisesRegex(ValueError, "finalized"):
            self.export()

    def test_zero_progress_without_any_advancement_file(self):
        (self.world / self.advances).unlink()
        (self.world / self.advances).parent.rmdir()
        with self.assertRaisesRegex(ValueError, "verified event"):
            self.export()
        write(self.summary, dict(self.info, verified_advancements={}))
        self.assertEqual(self.export()["baseline"]["completed_ids"], [])
        manifest = verify_checkpoint(self.checkpoint)
        restore_checkpoint(self.checkpoint, self.child)
        world = self.child / "resume/world"
        self.assertFalse((world / self.advances).exists())
        judge = JudgeState(GRAPH, self.child, [IRON], None, baseline=manifest["baseline"])
        snap = judge.reconcile_save(parse_authoritative_save(world, GRAPH["nodes"]), mono_ns())
        self.assertEqual(snap["inherited_advancements"], {})
        self.assertEqual(snap["offset_ms"], 10800000)
        self.assertFalse(snap["target_reached"])

    def test_baseline_must_match_archived_world(self):
        original = self.export()
        original["baseline"]["completed_ids"].remove(LATE)
        manifest = self.checkpoint / "manifest.json"
        write(manifest, original)
        (self.checkpoint / "manifest.sha256").write_text(
            hashlib.sha256(manifest.read_bytes()).hexdigest()
        )
        with self.assertRaisesRegex(ValueError, "progress mismatch"):
            restore_checkpoint(self.checkpoint, self.child)
        self.assertFalse(self.child.exists())

    def test_workspace_local_cargo_aliases_are_independent_files(self):
        (self.work / "binary").hardlink_to(self.work / "scripts/mine")
        self.export()
        restore_checkpoint(self.checkpoint, self.child)
        ws = self.child / "agent_workspace"
        self.assertEqual((ws / "binary").read_bytes(), (ws / "scripts/mine").read_bytes())
        self.assertFalse((ws / "binary").samefile(ws / "scripts/mine"))

    def test_workspace_not_mounted_is_distinct_from_empty(self):
        self.assertIsNone(workspace_digest(None)["source_files"])
        self.assertEqual(workspace_digest(None)["source"], "host_trace")
        self.assertEqual(workspace_digest(self.tmp / "missing")["source"], "unavailable")
        self.assertEqual(workspace_digest(self.work / "empty")["source_files"], 0)
        write(self.work / "test.py", b"print(1)")
        (self.work / "linked.py").symlink_to(self.summary)
        self.assertEqual(workspace_digest(self.work)["source_files"], 1)

    def test_no_free_unlock_before_resume_clock(self):
        baseline = self.export()["baseline"]
        clk = MatchClock(self.tmp / "clock.shm", writable=True, budget_ms=7200000)
        self.addCleanup(clk.close)
        judge = JudgeState(GRAPH, self.tmp, [IRON], None, clock=clk, baseline=baseline)
        clk.set_ready()
        judge.record_realtime_unlock("GetHereAgent", "made the advancement", "Stone Age", mono_ns())
        parsed = parse_authoritative_save(self.world, GRAPH["nodes"])
        ready = judge.reconcile_save(parsed, mono_ns())
        self.assertTrue(ready["integrity_ok"])
        self.assertEqual(ready["cumulative_wall_ms"], 10800000)
        judge.record_realtime_unlock(
            "GetHereAgent", "made the advancement", "Acquire Hardware", mono_ns()
        )
        self.progress[IRON]["done"] = True
        write(self.world / self.advances, self.progress)
        clk.start_running()
        snap = judge.reconcile_save(parse_authoritative_save(self.world, GRAPH["nodes"]), mono_ns())
        self.assertFalse(snap["integrity_ok"])
        self.assertFalse(snap["target_reached"])
        self.assertFalse((self.tmp / "target_reached.json").exists())
        self.assertEqual(snap["cumulative_wall_ms"], 10800000 + snap["wall_ms"])

    def test_tamper_and_traversal_fails_closed(self):
        self.export()
        with self.assertRaisesRegex(ValueError, "identity"):
            verify_checkpoint(self.checkpoint, expected_sha256="0" * 64)
        payload = self.checkpoint / "payload.zip"
        with zipfile.ZipFile(payload, "a") as archive:
            archive.writestr("workspace/../../outside", "bad")
        with self.assertRaisesRegex(ValueError, "payload"):
            restore_checkpoint(self.checkpoint, self.child)
        manifest = self.checkpoint / "manifest.json"
        altered = json.loads(manifest.read_text())
        altered["payload_sha256"] = hashlib.sha256(payload.read_bytes()).hexdigest()
        write(manifest, altered)
        with self.assertRaisesRegex(ValueError, "manifest"):
            verify_checkpoint(self.checkpoint)
        (self.checkpoint / "manifest.sha256").write_text(
            hashlib.sha256(manifest.read_bytes()).hexdigest()
        )
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            restore_checkpoint(self.checkpoint, self.child)
        self.assertFalse(self.child.exists())
        self.assertFalse((self.tmp / "outside").exists())


if __name__ == "__main__":
    unittest.main()
