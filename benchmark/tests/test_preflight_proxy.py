"""Exercise preflight cleanup and the opt-in research socket without a game or a provider."""

import http.client
import json
import socket
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from research.mock_proxy import mock_proxy
from scripts import preflight_concurrency as preflight


class PreflightTests(unittest.TestCase):
    def test_no_proxy_by_default_and_cleanup_on_boot_failure(self):
        args = Namespace(
            base_dir=Path("/unused"),
            mc_version="fixture",
            seed_dir=Path("/unused"),
            world_mem="8g",
            agent_mem="4g",
            server_mode="dedicated",
            render_mode="gpu",
            render_distance=8,
            sim_distance=6,
            max_fps=60,
            lp_threads=0,
            runtime=True,
            test_llm_proxy=False,
        )
        with (
            patch.object(preflight, "start_run", side_effect=TimeoutError) as start,
            patch.object(preflight, "stop_run") as stop,
            self.assertRaises(TimeoutError),
        ):
            preflight.run_one_slot(0, args, ("0-2", "3"))
        kwargs = start.call_args.kwargs
        self.assertIsNone(kwargs["proxy_socket"])
        self.assertEqual((kwargs["world_cpus"], kwargs["agent_cpus"]), ("0-2", "3"))
        stop.assert_called_once_with(kwargs["run_id"], args.base_dir)

    def test_proxy_streams_locally_and_releases_socket(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            with mock_proxy(root, 1, 0) as path:
                conn = http.client.HTTPConnection("localhost", timeout=3)
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(3)
                    sock.connect(str(path))
                    conn.sock = sock
                    conn.request("POST", "/v1/chat/completions", '{"stream":true}')
                    with conn.getresponse() as response:
                        self.assertEqual(response.status, 200)
                        self.assertIn(b"AUTH_OK", response.read())
            self.assertFalse(path.exists())
            row = json.loads((root / "world_state/telemetry/llm_telemetry.jsonl").read_text())
            self.assertEqual(row["inject_ttft_ms"], 1)
            self.assertGreater(row["output_tokens"], 0)
