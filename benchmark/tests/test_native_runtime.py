"""Backend dispatch, isolation and lifecycle using only disposable local fixtures."""

import contextlib
import io
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import __main__ as cli
from gethere import runtime as rt
from gethere import scheduler
from gethere.backends import native
from gethere.backends import preflight as pf
from gethere.evidence import atomic
from gethere.match_clock import MatchClock

TARGET = "minecraft:story/smelt_iron"
RUN = ["run", "--agent", "dsh", "--target", TARGET, "--seed", "-42"]
PAIR = ("1,2,3", "4")
PRIMARY = rt.ROOT / "configs/primary_v2.json"


class NativeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_preview_and_default_backend_have_no_side_effects(self):
        with (
            patch.object(subprocess, "Popen", side_effect=AssertionError("spawned")),
            patch.object(native, "instance", side_effect=AssertionError("locked")),
            patch.object(cli, "show") as show,
        ):
            cli.main(RUN)
            default = show.call_args.args[0]
            self.assertNotIn("backend", default)
            for argv in (["--backend", "native", *RUN], [*RUN, "--backend", "native"]):
                cli.main(argv)
                self.assertEqual(
                    show.call_args.args[0], dict(default, backend="native", included=False)
                )
            self.assertEqual(default["started"], 0)
            self.assertEqual(default["first"]["world_id"], "seed:-42")

    def test_rejects_concurrency_and_unknown_agent(self):
        for args in (
            [*RUN, "--backend", "docker"],
            ["batch", "--jobs", "2"],
            [*RUN, "--parallel", "2"],
            ["preflight", "--jobs", "2"],
            ["smoke", "--slot", "2"],
            [*RUN, "--agent", "other"],
        ):
            with (
                self.subTest(args=args),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                cli.main(["--backend", "native", *args])
        with self.assertRaisesRegex(ValueError, "slot 1"):
            rt.Trial(self.base, backend="native", slot=1, **rt.plan(PRIMARY)[0])
        with self.assertRaisesRegex(ValueError, "one slot"):
            cli.main(["batch", "--backend", "native", "--config", str(PRIMARY)])

    def test_one_native_worker_selects_one_frozen_queue(self):
        manifest = rt.read(PRIMARY)
        opts = ["--backend", "native", "--config", str(PRIMARY), "--workers"]
        with (
            patch.object(native, "instance", side_effect=AssertionError("locked")),
            patch.object(cli, "show") as show,
        ):
            for agent, model in manifest["models"].items():
                for op in ("batch", "plan"):
                    cli.main([op, *opts, agent])
                    info = show.call_args.args[0]
                    self.assertEqual(info["backend"], "native")
                    self.assertEqual((info["count"], info["jobs"], info["started"]), (60, 1, 0))
                    self.assertEqual(info["slot_agents"], [agent])
                    if op == "batch":
                        self.assertEqual(info["first"]["expected_model"], model)
                        self.assertEqual(info["first"]["primary_sha256"], cli.digest(PRIMARY))
            with self.assertRaisesRegex(ValueError, "one slot"):
                cli.main(["batch", *opts, "codex", "codex"])

    def test_preflight_must_match_backend_both_ways(self):
        path = self.base / "check.json"
        for saved, requested in (({}, "native"), ({"backend": "native"}, "docker")):
            atomic(path, saved)
            with self.assertRaisesRegex(ValueError, "backend mismatch"):
                rt.environment(self.base, "smoke", {}, 0, 60, path, PAIR, backend=requested)

    def test_native_inventory_does_not_require_docker_accounts_or_frozen_saves(self):
        with patch.object(native, "gpu", return_value=None), patch.object(cli, "show") as show:
            cli.main(["--backend", "native", "--base", str(self.base), "check"])
            report = show.call_args.args[0]
        self.assertFalse(report["ok"])
        self.assertNotIn("worlds", report)
        self.assertEqual(report["agents"], {})
        self.assertEqual(list(self.base.iterdir()), [])

    def test_cache_relocation_does_not_rewrite_image(self):
        cache = self.base / "mc_cache"
        manifest = cache / "versions/26.4.1/launch_meta.json"
        manifest.parent.mkdir(parents=True)
        values = {"version": "26.4.1", "classpath": "/old/client.jar:/old/lib.jar"}
        for key, name in (
            ("server_jar", "server.jar"),
            ("client_jar", "client.jar"),
            ("assets_dir", "assets"),
            ("natives_dir", "natives"),
            ("java_bin", "java"),
        ):
            path = cache / name
            path.mkdir() if key.endswith("_dir") else path.touch()
            values[key] = f"/old/{name}"
        atomic(manifest, values)
        with patch.dict(os.environ, GETHERE_JAVA=str(cache / "java")):
            meta = native._metadata(self.base)
        self.assertEqual(meta["server_jar"], str(cache / "server.jar"))
        self.assertEqual(meta["classpath"], f"{cache}/client.jar:{cache}/lib.jar")
        self.assertEqual(rt.read(manifest), values)

    @unittest.skipUnless(sys.platform == "linux" and os.geteuid() == 0, "Linux root lease")
    def test_instance_lock_is_not_per_directory_and_releases_on_failure(self):
        with (
            patch.object(native, "LOCK", self.base / "lease"),
            patch.object(native.platform, "machine", return_value="x86_64"),
        ):
            a, b = self.base / "one", self.base / "two"
            with (
                self.assertRaisesRegex(RuntimeError, "already active"),
                native.instance(a),
                native.instance(b),
            ):
                self.fail("admitted two jobs")
            self.assertFalse(b.exists())
            with native.instance(b):
                self.assertEqual((b / "runs").stat().st_mode & 0o777, 0o711)


class NativeLifecycleTests(unittest.TestCase):
    """Exercise the real clock, console socket, smoke adapter, evidence and fresh restore."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.addCleanup(native._LEASE.reset, native._LEASE.set(self.base))
        for name in ("runs", "stage", "seed"):
            (self.base / name).mkdir()
        (self.base / "seed/level.dat").write_bytes(b"fixture")
        self.enterContext(patch.object(native, "local_template", return_value=self.base / "seed"))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("spawned")))
        self.enterContext(patch.object(native, "_uids", return_value=(45600, 45601, 45602)))
        self.enterContext(patch.object(native.sandbox, "drain"))
        self.enterContext(patch.object(native.sandbox, "processes", return_value=()))
        self.enterContext(patch.object(rt, "gpu", return_value={"vram_mib": 42}))
        self.enterContext(patch.object(rt, "probe_codec", return_value="libx264"))
        self.enterContext(patch.object(rt.shutil, "which", return_value="fixture"))
        self.enterContext(patch.object(rt.shutil, "disk_usage", return_value=Mock(free=10**11)))
        self.enterContext(patch.object(os, "sched_getaffinity", return_value={0}, create=True))
        self.world = self.enterContext(patch.object(native, "World")).return_value
        self.world.ready = {"ready": True}
        self.world.proc.poll.return_value = None
        self.world.start.side_effect = self.boot_world
        self.world.close.side_effect = self.stop_world
        self.box = self.enterContext(patch.object(native.sandbox, "Sandbox")).return_value
        self.box.command = ["offline-fixture"]
        self.box.check.return_value = {"ok": True, "cpus": [4]}
        self.enterContext(patch.object(rt.Bridge, "execute", self.execute))
        self.rec = self.enterContext(patch.object(rt, "Recorder")).return_value
        self.rec.stop.return_value = self.rec.status.return_value = {"segments": ["test"]}
        self.mon = self.enterContext(patch.object(rt, "Monitor")).return_value
        self.mon.invalid, self.mon.samples = None, 1
        self.mon.stop.return_value = {"samples": 1}
        if sys.platform != "linux":
            trace = self.enterContext(patch.object(rt, "Workspace")).return_value
            trace.stop.return_value = {"gaps": 0}

    def boot_world(self):
        t = self.trial
        t.tel.mkdir(parents=True)
        self.device = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.device.close)
        self.device.bind(str(t.tel / "judge.sock"))
        self.box.workspace = t.root / "agent_workspace"
        self.box.workspace.mkdir(exist_ok=True)
        self.box.tmp = t.root / "tmp"
        self.box.tmp.mkdir()
        self.clock = MatchClock(t.tel / "clock.shm", writable=True, budget_ms=t.budget * 1000)
        self.addCleanup(self.clock.close)
        self.clock.set_ready()
        return self.clock

    def stop_world(self, reason):
        t = self.trial
        self.clock.freeze_timeout(reason)
        self.clock.set_settling()
        state = t.root / "world_state"
        world = state / "dedicated_server/world"
        player = world / "players/data/00000000-0000-0000-0000-000000000001.dat"
        player.parent.mkdir(parents=True)
        player.write_bytes(b"player")
        (world / "level.dat").write_bytes(b"world")
        (state / "game").mkdir()
        (state / "game/options.txt").write_text("options")
        atomic(
            t.tel / "judge_summary.json",
            {
                "finalized": True,
                "integrity_ok": True,
                "wall_ms": 1000,
                "offset_ms": t.offset,
                "verified_advancements": {},
            },
        )
        self.clock.set_finished()
        self.clock.close()
        self.device.close()

    def execute(self, argv, timeout, n):
        self.assertEqual(self.trial.bridge.cmd, ["offline-fixture"])
        if "-I" in argv:
            return 0, bytes(16) + b"\x89PNG\r\n\x1a\nfixture"
        counter = self.box.workspace / "gh_counter.txt"
        value = int(counter.read_text()) if counter.exists() else 0
        if "p.write_text" in argv[-1]:
            value += 1
            counter.write_text(str(value))
        return 0, str(value).encode()

    def run_fixture(self, parent=None):
        spec = (
            rt.resume_spec(parent / "checkpoint", 1)
            if parent
            else dict(agent="smoke", world_id="DEV42", target=TARGET, budget_s=1)
        )
        self.trial = rt.Trial(self.base, **spec, cpu_pair=PAIR, backend="native")
        return self.trial.run()

    def test_two_segments_share_time_and_workspace_without_docker(self):
        parent = None
        for i in (1, 2):
            result = self.run_fixture(parent)
            parent = self.trial.root
            self.assertEqual(
                result["failures"],
                [],
                (parent / "driver/errors.log").read_text()
                if (parent / "driver/errors.log").exists()
                else "",
            )
            self.assertEqual(result["phase"], "TIMEOUT")
            self.assertEqual(result["backend"], "native")
            self.assertEqual(result["smoke_value"], i)
            self.assertEqual(result["elapsed_ms"], i * 1000)
            self.assertFalse(result["included"])
            self.assertEqual(cli.verify_run(parent)["phase"], "TIMEOUT")
            self.assertFalse(self.trial.stage.exists())
            self.assertEqual(rt.read(parent / "run_meta.json")["sandbox"]["cpus"], [4])

    def test_primary_keeps_native_lease_model_and_ledger_across_continuation(self):
        spec = rt.read(PRIMARY)
        spec.update(world_ids=["S01"], targets=spec["targets"][:1], wall_seconds_per_trial=1)
        config = self.base / "config.json"
        atomic(config, spec)
        world = self.base / "eval_worlds_v1/frozen/templates/S01"
        world.mkdir(parents=True)
        (world / "level.dat").touch()
        slot = dict(
            world_cpus=PAIR[0],
            agent_cpus=PAIR[1],
            health_verdict="HEALTHY",
            recording=dict(rt.recording_profile("libx264"), ok=True),
        )
        checks = self.base / "preflight.json"
        atomic(checks, dict(backend="native", all_healthy=True, slots=[slot]))
        self.rec.stop.return_value = {"ok": True, "segments": ["test"]}
        model = spec["models"]["qwen4_cc"]
        info = {"model": "wrong", "ok": True}
        templates = {"S01": {"tree_sha256": "fixture"}}

        def trial(*args, **kwargs):
            self.trial = rt.Trial(*args, **kwargs)
            return self.trial

        def offline(name, uid, **options):
            self.assertEqual(name, "qwen4_cc")
            adapter = rt.adapters.create_adapter("smoke", **options)
            adapter.model = model
            return adapter

        args = ["--base", str(self.base), "batch", "--config", str(config), "--workers", "qwen4_cc"]
        command = [*args, "--backend", "native", "--execute"]
        with (
            patch.object(cli.os, "geteuid", return_value=0),
            patch.object(os, "chown"),
            patch.object(cli.signal, "signal"),
            patch.object(cli, "slots_locked", return_value=contextlib.nullcontext([PAIR])),
            patch.object(native, "instance", return_value=contextlib.nullcontext()),
            patch.object(scheduler, "Trial", side_effect=trial),
            patch.object(cli, "show") as show,
            patch.object(cli, "validate_templates", return_value=templates),
            patch.object(rt, "validate_templates", return_value=templates),
            patch.object(rt, "validate_play_world") as verify_world,
            patch.object(native, "check_adapter", return_value=info),
            patch.object(native, "NativeCLI", side_effect=offline),
            patch.object(pf, "preflight", return_value=checks) as pre,
        ):
            with self.assertRaisesRegex(ValueError, "model differs"):
                cli.main(command)
            pre.assert_not_called()
            info["model"] = model
            cli.main(command)
            summary = show.call_args.args[0]
            self.assertEqual(summary["outcomes"], {"TIMEOUT": 1})
            self.assertTrue(self.trial.status["included"])
            self.assertEqual(self.trial.status["backend"], "native")
            self.assertEqual(self.trial.status["model"], model)
            verify_world.assert_called_once()
            suffix = ["--continue-batch", summary["batch"]]
            with self.assertRaisesRegex(ValueError, "backend"):
                cli.main([*args, *suffix])
            cli.main([*command, *suffix])
            self.assertEqual(show.call_args.args[0]["reason"], "complete")
            pre.assert_called_once_with(self.base, PAIR, self.trial.cancel)

    def test_bad_affinity_never_starts_clock_or_adapter_and_reaps_resources(self):
        self.box.check.return_value = {"ok": True, "cpus": [0]}
        result = self.run_fixture()
        self.assertEqual(result["phase"], "INVALID_ENV")
        self.assertNotIn("start_ns", result)
        self.assertFalse((self.trial.root / "checkpoint").exists())
        self.rec.start.assert_not_called()
        self.world.close.assert_called_once()
        self.box.close.assert_called_once()
        self.assertFalse(self.trial.stage.exists())
