"""Fixture-only tests for Native DEV42. No game, GPU, container or model."""

import errno
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere.backends import preflight as pf


class NativePreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        (self.base / "runs").mkdir()
        self.pair = ("1,2,3", "4")
        self.render_log = (
            "[12:00:00] [Render thread/WARN]: Device [llvmpipe] does not support Vulkan 1.2\n"
            "[12:00:01] [Render thread/INFO]: Using graphics backend Vulkan, using drivers: NVIDIA 580\n"
            "[12:00:01] [Render thread/INFO]: Using graphics device: NVIDIA RTX 6000 (NVIDIA)\n"
            "[12:00:01] [Render thread/INFO]: Using graphics device extensions: VK_KHR_swapchain\n"
        )
        self.cancel = Mock()
        self.cancel.is_set.return_value = self.cancel.wait.return_value = False
        self.seed = self.enterContext(
            patch.object(pf, "local_template", return_value=self.base / "DEV42")
        )
        self.nbt = self.enterContext(patch.object(pf, "_nbt", return_value={"data": {"seed": 42}}))
        self.factory = self.enterContext(patch.object(pf, "NativeBackend"))
        self.backend = self.factory.return_value
        self.backend.world.proc.poll.return_value = None
        self.backend.sandbox.command = ["sandbox"]
        self.backend.start.side_effect = self.boot
        self.backend.world.close.side_effect = self.settle
        self.backend.close.side_effect = self.release
        self.recorder = self.enterContext(patch.object(pf, "Recorder"))
        self.enterContext(patch.object(pf, "probe_codec", return_value="libx264"))
        self.recorder.return_value.stop.return_value = {"ok": True, "frames": 60, "segments": 1}
        self.popen = self.enterContext(patch.object(pf.subprocess, "Popen"))
        self.proc = self.popen.return_value.__enter__.return_value
        self.proc.poll.side_effect = [None, 0, 0]
        self.proc.returncode = 0
        self.killpg = self.enterContext(patch.object(pf.os, "killpg"))
        self.enterContext(patch.object(pf, "gpu", return_value={"vram_mib": 900, "gpu_pct": 24}))

    def boot(self, on_ready):
        trial = self.trial = self.factory.call_args.args[0]
        workspace = self.backend.sandbox.workspace = trial.root / "staged"
        workspace.mkdir()
        trial.tel.mkdir(parents=True)
        on_ready()
        script = workspace / pf.VERIFY.name
        self.assertEqual(script.stat().st_mode & 0o777, 0o444)
        self.assertEqual(script.read_bytes(), pf.VERIFY.read_bytes())
        verify = {
            "isolation": dict.fromkeys(
                (
                    "is_non_root",
                    "rootfs_readonly",
                    "network_isolated",
                    "fb_shm_readonly",
                    "audio_shm_readonly",
                    "mc_hidden_from_proc",
                ),
                True,
            ),
            "offline_rust": {"ok": True},
            "input_audio_perf": {
                "steady_motion": {"avg_new_fps": 50, "p99_frame_ms": 31},
                "mouse_probes_changed": "15/15",
                "hotkey_blocked": True,
            },
        }
        (workspace / "verify_report.json").write_text(json.dumps(verify))
        return {"clock_start": {"start_mono_ns": 200}}

    def settle(self, reason):
        self.assertEqual(reason, pf.STOP_MANUAL)
        tel = self.trial.tel
        if self.render_log is not None:
            (tel / "mc_stdout.log").write_text(self.render_log)
        (tel / "capture_perf.jsonl").write_text('{"cap_avg_ms":2,"new_fps":50}\n')
        (tel / "audio_perf.jsonl").write_text('{"eff_hz":48000}\n')
        (tel / "judge_summary.json").write_text('{"stats":{"play_time_ticks":800}}')

    def release(self):
        self.backend.world.close.assert_called_once()
        self.backend.sandbox.workspace.rename(self.trial.root / "agent_workspace")

    def test_pinned_dev42_motion_with_recording_and_shared_grading(self):
        old = os.umask(0o077)
        try:
            path = pf.preflight(self.base, self.pair, self.cancel)
        finally:
            os.umask(old)
        data = json.loads(path.read_text())
        self.seed.assert_called_once_with(self.base)
        self.assertTrue(self.trial.id.startswith("preflight_"))
        self.assertIsNone(self.trial.resume)
        self.assertEqual(self.trial.target, "")
        self.assertEqual(self.trial.root.stat().st_mode & 0o777, 0o711)
        self.assertEqual(data["backend"], "native")
        self.assertTrue(data["all_healthy"])
        self.assertEqual(data["host_metrics"]["gpu_vram_peak_mib"], 900)
        (slot,) = data["slots"]
        self.assertEqual((slot["world_cpus"], slot["agent_cpus"]), self.pair)
        self.assertEqual(slot["video"]["steady_motion_fps"], 50)
        self.assertEqual(slot["health_verdict"], "HEALTHY")
        self.assertEqual(
            slot["renderer"],
            {
                "backend": "Vulkan",
                "driver": "NVIDIA 580",
                "device": "NVIDIA RTX 6000 (NVIDIA)",
                "software": False,
            },
        )
        self.assertEqual(slot["recording"]["frames"], 60)
        self.recorder.assert_called_once_with(
            self.trial.root / "ipc", self.trial.root / "recording", 200, codec="libx264"
        )
        command = self.popen.call_args.args[0]
        self.assertEqual(command[0], "sandbox")
        self.assertIn("GETHERE_SETTLE_S=30.0", command)
        self.assertIn("/opt/venv/bin/python3", command)
        self.assertEqual(command[-1], "/workspace/run_pipeline_verify.py")
        self.killpg.assert_not_called()

    def test_fast_software_fallback_is_invalid_even_with_gpu_metrics(self):
        self.render_log += (
            "[04:43:16] [Render thread/ERROR]: Failed to create backend Vulkan\n"
            "[04:43:16] [Render thread/INFO]: Using graphics backend OpenGL, using drivers: "
            "4.5 (Core Profile) Mesa 21.2.6\n"
            "[04:43:16] [Render thread/INFO]: Using graphics device: "
            "llvmpipe (LLVM 12.0.0, 256 bits) (Mesa/X.org)\n"
        )
        with self.assertRaisesRegex(RuntimeError, "DEV42 preflight failed"):
            pf.preflight(self.base, self.pair, self.cancel)
        report = json.loads((self.base / f"{self.trial.id}.json").read_text())
        slot = report["slots"][0]
        self.assertFalse(report["all_healthy"])
        self.assertEqual(report["render_mode"], "gpu")
        self.assertEqual(slot["renderer"]["backend"], "OpenGL")
        self.assertTrue(slot["renderer"]["software"])
        self.assertEqual(slot["health_verdict"], "INVALID")
        self.assertEqual(slot["reasons"], ["software_renderer"])

    def test_no_log_cannot_confirm_gpu_rendering(self):
        self.render_log = None
        with self.assertRaisesRegex(RuntimeError, "DEV42 preflight failed"):
            pf.preflight(self.base, self.pair, self.cancel)
        report = json.loads((self.base / f"{self.trial.id}.json").read_text())
        self.assertFalse(report["all_healthy"])
        self.assertIsNone(report["slots"][0]["renderer"]["software"])
        self.assertIn("renderer_unverified", report["slots"][0]["reasons"])

    def test_missing_recording_invalidates_otherwise_healthy_slot(self):
        self.recorder.return_value.stop.return_value = {"ok": True, "frames": 0, "segments": 0}
        with self.assertRaisesRegex(RuntimeError, "DEV42 preflight failed"):
            pf.preflight(self.base, self.pair, self.cancel)
        report = json.loads((self.base / f"{self.trial.id}.json").read_text())
        self.assertFalse(report["all_healthy"])
        self.assertIn("missing_or_invalid_recording", report["slots"][0]["reasons"])

    def test_cancel_reaps_verifier_and_stops_recorder_world_and_sandbox(self):
        self.cancel.wait.return_value = True
        self.proc.poll.side_effect = None
        self.proc.poll.return_value = None
        with self.assertRaises(InterruptedError):
            pf.preflight(self.base, self.pair, self.cancel)
        self.killpg.assert_called_once_with(self.proc.pid, pf.signal.SIGKILL)
        self.recorder.return_value.stop.assert_called_once()
        self.backend.close.assert_called_once()
        self.assertFalse(list(self.base.glob("*.json")))

    def test_refuse_non_dev_seed_before_motion(self):
        self.nbt.return_value = {"data": {"seed": -42}}
        with self.assertRaisesRegex(ValueError, "DEV42"):
            pf.preflight(self.base, self.pair, self.cancel)
        self.popen.assert_not_called()
        self.recorder.assert_not_called()
        self.backend.close.assert_called_once()


class PipelineVerifierTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("verify", pf.VERIFY)
        self.verify = importlib.util.module_from_spec(spec)
        # Keep the host tests stdlib-only, independent of the installed agent SDK.
        modules = {"numpy": Mock(), "PIL": Mock(), "gethere_client": Mock()}
        with patch.dict(sys.modules, modules), patch.object(sys, "path", sys.path.copy()):
            spec.loader.exec_module(self.verify)
        self.enterContext(patch.dict(os.environ, {"GETHERE_INPUT_FD": "9"}))

    def test_native_rust_receives_only_the_preconnected_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / "template"
            (template / "src").mkdir(parents=True)
            src = template / "src/main.rs"
            src.write_text("fn main() {}")
            src.chmod(0o444)
            original = shutil.copytree

            def copy(_, dest, *args, **kwargs):
                return original(template, dest)

            # Mock the sandbox path lookup without replacing shutil's recursive copier.
            with (
                patch.object(self.verify, "Path", return_value=root / "project"),
                patch.object(self.verify, "shutil", copytree=copy),
                patch.object(self.verify.subprocess, "run") as run,
            ):
                run.return_value = Mock(
                    returncode=0, stdout='RUST_SANDBOX_OK ping={"ok":true}', stderr=""
                )
                self.assertTrue(self.verify.check_offline_rust()["ok"])
                self.assertNotIn("pass_fds", run.call_args_list[0].kwargs)
                self.assertEqual(run.call_args_list[1].kwargs["pass_fds"], (9,))
            self.assertEqual(src.read_text(), "fn main() {}")

    def test_no_proc_or_outbound_probe_required_for_native(self):
        with (
            patch.object(os, "getuid", return_value=12345),
            patch.object(Path, "write_text", side_effect=PermissionError),
            patch.object(Path, "exists", return_value=False),
            patch.object(os, "open", side_effect=PermissionError),
            patch.object(os, "listdir", side_effect=AssertionError),
            patch.object(
                self.verify.socket, "socket", side_effect=PermissionError(errno.EPERM, "denied")
            ),
            patch.object(self.verify.socket, "create_connection", side_effect=AssertionError),
        ):
            result = self.verify.check_isolation()
        self.assertTrue(all(result.values()))
