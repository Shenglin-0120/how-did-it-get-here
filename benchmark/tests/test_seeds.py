"""Exercise world selection without starting a game, container or model."""

import contextlib
import gzip
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere import __main__ as cli
from gethere import runtime as rt
from gethere import seed_manager as seeds

RUN = ["run", "--agent", "codex", "--target", "minecraft:story/smelt_iron"]
PRIMARY = rt.ROOT / "configs/primary_v1.json"


def fixture_world(meta, stage, seed, **settings):
    """Minimal gzip NBT records with the same keys and types as vanilla 26.4.1."""

    def text(s):
        return struct.pack(">H", len(s)) + s.encode("ascii")

    def compound(fields):
        body = b""
        for key, value in fields.items():
            if isinstance(value, dict):
                kind, payload = 10, compound(value)
            elif isinstance(value, str):
                kind, payload = 8, text(value)
            elif key == "seed":
                kind, payload = 4, struct.pack(">q", value)
            else:
                kind, payload = 1, bytes([value])
            body += bytes([kind]) + text(key) + payload
        return body + b"\0"

    def write(name, fields):
        p = stage / "world" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(gzip.compress(b"\x0a\0\0" + compound(fields)))

    write(
        "level.dat",
        {
            "Data": {
                "Version": {"Name": meta["version"]},
                "GameType": 0,
                "allowCommands": 0,
                "difficulty_settings": {"difficulty": settings["difficulty"]},
            }
        },
    )
    write("data/minecraft/world_gen_settings.dat", {"data": {"seed": int(seed)}})
    write(
        "data/minecraft/game_rules.dat",
        {
            "data": {
                "minecraft:respawn_radius": 0,
                "minecraft:keep_inventory": 0,
                "minecraft:reduced_debug_info": 0,
            }
        },
    )


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.base = ["--base", str(self.root)]
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")))

    def test_preview_preserves_signed_64_bit_seeds_without_creating_worlds(self):
        with (
            patch.object(cli, "slots_locked") as lock,
            patch.object(cli, "preflight") as preflight,
            patch.object(cli, "Trial") as trial,
            patch.object(cli, "show") as show,
        ):
            for seed in (0, 42, -(2**63), 2**63 - 1):
                with self.subTest(seed=seed):
                    cli.main([*self.base, *RUN, "--seed", str(seed)])
                    preview = show.call_args.args[0]
                    self.assertEqual(preview["started"], 0)
                    self.assertEqual(preview["first"]["world_id"], f"seed:{seed}")
                    t = rt.Trial(self.root, **preview["first"])
                    self.assertFalse(t.status["included"])
                    self.assertEqual(t.prompt, "Complete the Minecraft advancement “Acquire Hardware”.")
            lock.assert_not_called()
            preflight.assert_not_called()
            trial.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_seed_only_selects_a_single_run(self):
        invalid = ("", "1.2", "x", "1\nlevel-name=other", str(2**63), str(-(2**63) - 1))
        cases = [
            RUN,
            [*RUN, "--seed", "42", "--world", "S01"],
            [*RUN, "--world", "seed:42"],
            ["batch", "--seed", "42"],
            *([*RUN, "--seed", value] for value in invalid),
        ]
        for args in cases:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    cli.parser().parse_args(args)
                self.assertEqual(error.exception.code, 2)

    def test_seed_list_is_unscored_and_uses_the_common_queue(self):
        path = self.root / "seeds.json"
        args = [*self.base, *RUN, "--seeds", str(path), "--parallel", "2"]
        for bad in ([], {}, [True], [1.0], [0, "00"], [2**63]):
            path.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                cli.main(args)
        path.write_text(json.dumps([0, "-42", 2**63 - 1]))
        with (
            patch.object(cli, "show") as show,
            patch.object(cli, "preflight", return_value=self.root / "check") as pre,
            patch.object(
                cli, "slots_locked", return_value=contextlib.nullcontext([("0", "1"), ("2", "3")])
            ),
            patch.object(cli.os, "geteuid", return_value=0),
            patch.object(cli.signal, "signal"),
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**12)),
            patch.object(cli.adapters, "preflight"),
            patch.object(cli, "batch", return_value={"review_needed": False}) as batch,
            patch.object(cli, "validate_templates") as frozen,
        ):
            cli.main(args)
            pre.assert_not_called()
            self.assertEqual(show.call_args.args[0]["jobs"], 2)
            cli.main([*args, "--execute"])
            self.assertEqual(pre.call_args.args[1], [0, 1])
            specs = batch.call_args.args[1]
            self.assertEqual(
                [s["world_id"] for s in specs], ["seed:0", "seed:-42", f"seed:{2**63 - 1}"]
            )
            self.assertTrue(all(s["acceptance"] and "primary_sha256" not in s for s in specs))
            frozen.assert_not_called()

    def test_custom_run_keeps_preflight_and_frozen_runs_still_check_templates(self):
        pairs = [("0", "1"), ("2", "3"), ("4", "5")]
        check = self.root / "preflight.json"
        with (
            patch.object(cli.os, "geteuid", return_value=0),
            patch.object(cli.signal, "signal"),
            patch.object(cli, "slots_locked", return_value=contextlib.nullcontext(pairs)),
            patch.object(cli.shutil, "disk_usage", return_value=Mock(free=10**12)),
            patch.object(cli, "validate_templates", side_effect=FileNotFoundError) as frozen,
            patch.object(cli.adapters, "preflight") as adapter,
            patch.object(cli, "preflight", return_value=check) as preflight,
            patch.object(cli, "Trial") as trial,
            patch.object(cli, "batch", side_effect=AssertionError("Unexpected batch dispatch")),
            patch.object(cli, "show"),
        ):
            trial.return_value.run.return_value = dict(
                phase="TIMEOUT", review_needed=False, failures=[]
            )
            cli.main([*self.base, *RUN, "--seed", "-42", "--execute"])
            frozen.assert_not_called()
            adapter.assert_called_once_with("codex", {})
            preflight.assert_called_once_with(self.root, [0], pairs)
            self.assertEqual(trial.call_args.kwargs["world_id"], "seed:-42")
            self.assertEqual(trial.call_args.kwargs["preflight_path"], check)
            for args in ([*RUN, "--world", "S01"], ["batch", "--config", str(PRIMARY), "--jobs", "3"]):
                with self.subTest(args=args), self.assertRaises(FileNotFoundError):
                    cli.main([*self.base, *args, "--execute"])
            self.assertEqual(frozen.call_count, 2)
            trial.return_value.run.assert_called_once()

    def test_custom_world_cannot_enter_primary_through_manifest_or_trial(self):
        manifest = rt.read(PRIMARY)
        manifest["world_ids"] = ["seed:42"]
        with self.assertRaises(ValueError):
            rt.plan(raw=json.dumps(manifest).encode())
        spec = dict(rt.plan(PRIMARY)[0], world_id="seed:42")
        with self.assertRaises(ValueError):
            rt.Trial(self.root, **spec)

    def test_templates_are_checked_reused_and_distinct_from_dev42(self):
        launch = self.root / "mc_cache/versions/26.4.1/launch_meta.json"
        launch.parent.mkdir(parents=True)
        launch.write_text(json.dumps({"version": "26.4.1", "server_jar": str(launch)}))
        with patch.object(seeds, "_generate", side_effect=fixture_world) as generate:
            local = seeds.local_template(self.root, "42")
            dev = seeds.local_template(self.root)
            self.assertNotEqual(dev, local)
            self.assertEqual(local, seeds.local_template(self.root, "0042"))
            self.assertEqual(generate.call_count, 2)
            rt.validate_play_world(self.root, local, "seed:42")
            with self.assertRaises(ValueError):
                rt.validate_play_world(self.root, local, "seed:0")
            (local / "extra").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                seeds.local_template(self.root, "42")
            self.assertEqual(generate.call_count, 2)

    def test_only_complete_templates_are_published(self):
        launch = self.root / "launch_meta.json"
        launch.write_text(json.dumps({"version": "26.4.1", "server_jar": str(launch)}))
        dest = self.root / "template"
        with patch.object(seeds, "_generate", side_effect=RuntimeError("failed")):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                seeds.generate_seed_template(launch, "0", dest)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob(".generate-*")))
        with patch.object(seeds, "_generate", side_effect=fixture_world):
            seeds.generate_seed_template(launch, "0", dest)
            rt.validate_play_world(self.root, dest, "seed:0")
