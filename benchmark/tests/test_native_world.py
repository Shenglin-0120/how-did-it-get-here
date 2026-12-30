"""Offline tests. No game, display, privileged operations or model requests."""

import os
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from gethere import match_clock as clock
from gethere.backends import world


def frame(path, *, hearts=10, red=True):
    # Slot 1 is active. Paint a red mushroom behind the hotbar, then the HUD.
    pixels = bytearray((20, 20, 210, 255) if red else (0, 0, 0, 255)) * (1280 * 720)

    def paint(x, y, color):
        i = (y * 1280 + x) * 4
        pixels[i : i + 3] = bytes(color)

    for x in range(379, 379 + hearts * 24, 24):
        paint(x, 613, (0, 0, 255))
        paint(x - 12, 613, (0, 0, 0))
        paint(x, 628, (0, 0, 0))
    with path.open("wb") as file:
        file.write(struct.pack("<8I3Q", 0x47484642, 1, 1280, 720, 5120, 4, 1, 0, 4, 1, 3))
        file.seek(128 + len(pixels))
        file.write(pixels)


class NativeWorldTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        root = base / "runs/test"
        root.mkdir(parents=True)
        self.trial = SimpleNamespace(
            base=base,
            root=root,
            id="test",
            budget=60,
            target="minecraft:story/smelt_iron",
            tel=root / "world_state/telemetry",
            seed=base / "seed",
            resume=None,
            cancel=threading.Event(),
        )
        self.trial.seed.mkdir()
        (self.trial.seed / "level.dat").write_bytes(b"seed")
        self.world = world.World(self.trial, uid=41300, cpus="0,1,2")
        self.chown = self.enterContext(patch.object(os, "chown"))
        self.run = self.enterContext(patch.object(world.subprocess, "run"))
        network = self.enterContext(patch.object(world.socket, "socket"))
        network.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 35132)
        self.spawn = self.enterContext(patch.object(world.subprocess, "Popen"))
        self.spawn.return_value.poll.return_value = None
        self.killpg = self.enterContext(patch.object(os, "killpg", side_effect=ProcessLookupError))
        self.addCleanup(self.world.close, clock.STOP_MANUAL)

    def test_hud_rejects_splash_and_accepts_hearts_over_red_background(self):
        path = self.trial.root / "fb"
        path.write_bytes(b"unfinished")
        self.assertIsNone(world._hud(path, rejoined=False))
        frame(path, hearts=0)
        self.assertIsNone(world._hud(path, rejoined=True))
        frame(path)
        self.assertEqual(world._hud(path, rejoined=False)["hearts"], 10)
        frame(path, hearts=1, red=False)
        self.assertIsNone(world._hud(path, rejoined=False))
        self.assertEqual(world._hud(path, rejoined=True)["detector"], "rejoin_fallback")

    def test_virtualgl_is_opt_in_and_does_not_inherit_preloads(self):
        with patch.dict(os.environ, {"GH_VGLRUN": "/bad", "LD_PRELOAD": "/bad"}, clear=True):
            env = self.world._environment(self.trial.root)
            self.assertNotIn("GH_VGLRUN", env)
            os.environ["GETHERE_NATIVE_GRAPHICS"] = "virtualgl"
            with patch.object(world.shutil, "which", return_value="/opt/VirtualGL/bin/vglrun"):
                env = self.world._environment(self.trial.root)
            self.assertEqual(env["GH_VGLRUN"], "/opt/VirtualGL/bin/vglrun")
            self.assertNotIn("LD_PRELOAD", env)
            with patch.object(world.shutil, "which", return_value=None):
                with self.assertRaisesRegex(FileNotFoundError, "vglrun"):
                    self.world._environment(self.trial.root)
            os.environ["GETHERE_NATIVE_GRAPHICS"] = "custom wrapper"
            with self.assertRaisesRegex(ValueError, "GETHERE_NATIVE_GRAPHICS"):
                self.world._environment(self.trial.root)

    def test_private_launch_ready_without_running_then_settle_and_finish(self):
        w = self.world

        def boot(*args, **kwargs):
            (w.ipc / "audio.shm").touch()
            frame(w.ipc / "fb.shm")
            (w.tel / "server_stdout.log").write_text("GetHereAgent joined the game\n")
            return self.spawn.return_value

        env = {"HTTPS_PROXY": "hidden", "OPENAI_API_KEY": "hidden", "JAVA_TOOL_OPTIONS": "hidden"}
        self.spawn.side_effect = boot
        with patch.dict(os.environ, env), patch.object(Path, "is_socket", return_value=True):
            live = w.start()
        self.assertIs(live, w.clock)
        self.assertEqual(live.read()["phase"], clock.PHASE_READY)
        self.assertEqual(live.read()["start_mono_ns"], 0)
        self.assertEqual(w.ready["detector"], "survival_hearts")
        args, opts = self.spawn.call_args
        self.assertEqual(args[0][:3], ["taskset", "--cpu-list", "0,1,2"])
        self.assertEqual((opts["user"], opts["group"], opts["extra_groups"]), (41300, 41300, ()))
        self.assertTrue(opts["start_new_session"])
        self.assertFalse(env.keys() & opts["env"].keys())
        self.assertEqual(opts["env"]["BUDGET_MS"], "60000")
        self.assertEqual(opts["env"]["GH_PORT"], "35132")
        self.assertEqual(opts["env"]["TARGET_ADVANCEMENTS"], self.trial.target)
        self.assertEqual(self.run.call_args.kwargs["env"], opts["env"])
        for path in (w.ipc, w.state, w.tel):
            self.assertIn(call(path, 41300, 41300), self.chown.call_args_list)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        for path in w.ipc.glob("*.shm"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o444)
        (w.state / "dedicated_server/world/level.dat").write_bytes(b"changed")
        self.assertEqual((self.trial.seed / "level.dat").read_bytes(), b"seed")
        live.start_running()
        live.freeze_timeout(clock.STOP_TARGET_REACHED)
        w.proc.terminate.side_effect = lambda: self.assertEqual(
            live.read()["phase"], clock.PHASE_SETTLING
        )
        w.close(clock.STOP_MANUAL)
        w.close(clock.STOP_MANUAL)
        self.spawn.return_value.terminate.assert_called_once()
        self.assertFalse(Path(opts["env"]["HOME"]).exists())
        saved = clock.MatchClock(live.path)
        self.addCleanup(saved.close)
        self.assertEqual(saved.read()["phase"], clock.PHASE_FINISHED)
        self.assertEqual(saved.read()["stop_reason"], clock.STOP_TARGET_REACHED)

    def test_fresh_resume_stages_only_needed_files_and_cleans_up_on_cancel(self):
        w = self.world
        resume = self.trial.resume = self.trial.root / "resume"
        (resume / "game").mkdir(parents=True)
        (resume / "baseline.json").write_text("{}")
        (resume / "game/options.txt").write_text("guiScale:1")
        (resume / "game/other").touch()
        self.trial.seed = resume / "world"
        self.trial.seed.mkdir()
        (self.trial.seed / "level.dat").write_bytes(b"checkpoint")
        self.trial.cancel.wait = Mock(return_value=True)
        with self.assertRaises(InterruptedError):
            w.start()
        staged = Path(self.spawn.call_args.kwargs["env"]["GH_RESUME"])
        self.assertEqual((staged / "baseline.json").read_text(), "{}")
        self.assertEqual((staged / "game/options.txt").read_text(), "guiScale:1")
        self.assertFalse((staged / "game/other").exists())
        self.assertEqual((w.state / "dedicated_server/world/level.dat").read_bytes(), b"checkpoint")
        self.spawn.return_value.terminate.assert_called_once()
        self.assertIsNone(w.clock)
        self.assertIsNone(w._runtime)

    def test_root_uid_and_template_links_rejected_before_launch(self):
        with self.assertRaises(ValueError):
            world.World(self.trial, uid=0, cpus="1")
        (self.trial.seed / "unexpected").symlink_to(self.trial.seed / "level.dat")
        with self.assertRaisesRegex(ValueError, "Unexpected link"):
            self.world.start()
        self.spawn.assert_not_called()

    def test_early_failure_never_uses_hud_before_server_join(self):
        self.trial.cancel.wait = Mock(return_value=False)
        proc = self.spawn.return_value
        proc.poll.side_effect = [None, 1, 1]
        with (
            patch.object(world, "_hud") as hud,
            self.assertRaisesRegex(RuntimeError, "during boot"),
        ):
            self.world.start()
        hud.assert_not_called()
        self.killpg.assert_called_once_with(proc.pid, world.signal.SIGTERM)
        self.assertFalse(Path(self.spawn.call_args.kwargs["env"]["HOME"]).exists())
        self.assertIsNone(self.world.clock)

    def test_xauth_failure_releases_private_home_before_launch(self):
        self.run.side_effect = FileNotFoundError("xauth")
        with self.assertRaisesRegex(FileNotFoundError, "xauth"):
            self.world.start()
        self.spawn.assert_not_called()
        self.assertFalse(Path(self.run.call_args.kwargs["env"]["HOME"]).exists())
        self.assertIsNone(self.world.clock)
