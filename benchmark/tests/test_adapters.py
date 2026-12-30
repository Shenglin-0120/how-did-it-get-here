"""Offline adapter checks. No credentials, provider, actual CLI or game required."""

import contextlib
import hashlib
import http.client
import io
import json
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gethere.adapters import (
    client,
    create_adapter,
    host,
    mcp_stdio,
    preflight,
    register_adapter,
    route,
)
from gethere.adapters.dsh_config import make_config


class TestAdapters(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_registry_and_no_silent_downgrade(self):
        key = "test_adapter_" + str(id(self))
        register_adapter(key, lambda **kw: kw)
        self.assertTrue(preflight(key)["registered"])
        self.assertEqual(
            create_adapter(key, config={}, stage=self.root, logs=self.root)["stage"], self.root
        )
        with self.assertRaises(ValueError):
            register_adapter(key, lambda: None)
        for name, model in host.DEFAULT_MODELS.items():
            a = create_adapter(name, config={}, stage=self.root, logs=self.root)
            self.assertEqual(a.model, model)
            with self.assertRaises(NotImplementedError):
                create_adapter(name, config={"resume_mode": "full"}, stage=self.root, logs=self.root)

    def test_portable_defaults_and_explicit_proxy(self):
        with patch.object(Path, "home", return_value=self.root):
            _, box, files = host._options("codex", {})
        self.assertEqual(box, "gethere-cli")
        self.assertEqual(files["login"], self.root / host.LOGINS["codex"])
        self.assertIsNone(host._ca_cert({}))
        with self.assertRaises(FileNotFoundError):
            host._ca_cert({"dsh_ca": self.root / "missing.pem"})
        args = (self.root, "test-client", "test-image", files, box)
        for proxy in ("http://proxy.invalid:8080", "https://proxy.invalid"):
            cmd = host._base_cmd("codex", {"proxy": proxy}, *args)
            self.assertIn("HTTPS_PROXY=" + proxy, cmd)
            self.assertIn("http_proxy=" + proxy, cmd)
        for proxy in ("http://user:password@proxy.invalid", "http://proxy.invalid/?token=secret"):
            with self.assertRaises(ValueError):
                host._base_cmd("codex", {"proxy": proxy}, *args)

    def test_isolated_staging_no_secret_copies(self):
        for name in host.DEFAULT_MODELS:
            stage = self.root / name
            logs = self.root / ("logs-" + name)
            home = self.root / ("account-" + name)
            stage.mkdir()
            logs.mkdir()
            login = home / host.LOGINS[name]
            login.parent.mkdir(parents=True)
            login.write_text("dummy-auth-fixture")
            cli = self.root / ("binary-" + name)
            if name == "dsh":
                for rel in ("runtime/bin/node", "node_modules/@deepseek-ai/dsh/lib/bin.js"):
                    path = cli / rel
                    path.parent.mkdir(parents=True)
                    path.touch()
            elif name == "codex":
                for file in (cli, cli.with_name(host.CODEX_HOST)):
                    file.write_text(file.name)
                    file.chmod(0o755)
            else:
                cli.write_text("fixture")
                cli.chmod(0o755)
            config = {"home": str(home), "binary": str(cli), "devbox": "test-devbox"}
            if name == "dsh":
                ca = self.root / "custom-ca.pem"
                ca.touch()
                config["dsh_ca"] = str(ca)
            a = create_adapter(name, config=config, stage=stage, logs=logs)
            with (
                patch("subprocess.check_output", return_value="true sha256:fixture"),
                patch.object(host, "_probe_codex") as probe,
            ):
                a.prepare()
            if name == "codex":
                probe.assert_called_once_with(a.stage, "sha256:fixture", a.container + "-probe")
                self.assertNotIn(str(cli), " ".join(a.cmd))
                self.assertEqual((stage / "codex").read_text(), cli.name)
                self.assertEqual((stage / host.CODEX_HOST).read_text(), host.CODEX_HOST)
            else:
                probe.assert_not_called()
            self.assertIn("--network=container:test-devbox", a.cmd)
            self.assertIn("HOME=/home/agent", a.cmd)
            self.assertFalse(any(x.upper().startswith(("HTTP_PROXY=", "HTTPS_PROXY=")) for x in a.cmd))
            self.assertIn("--read-only", a.cmd)
            cache = [
                arg for arg in a.cmd if arg.startswith("/tmp/node-addon-native-custom-loader-1001:")
            ]
            self.assertEqual(bool(cache), name == "dsh")
            if name == "dsh":
                self.assertIn(",exec,", cache[0])
                self.assertIn("mode=0700", cache[0])
                self.assertIn(f"type=bind,src={ca},dst=/run/ca.pem,readonly", a.cmd)
            self.assertIn(f"type=bind,src={login},dst=/run/login,readonly", a.cmd)
            self.assertFalse(any(f"src={home}," in arg for arg in a.cmd))
            self.assertEqual(
                (stage / "mcp_stdio.py").read_bytes(), Path(mcp_stdio.__file__).read_bytes()
            )
            for path in self.root.rglob("*"):
                if path.is_file() and path != login and (stage in path.parents or logs in path.parents):
                    self.assertNotIn("dummy-auth-fixture", path.read_text())
            if name == "agy":
                self.assertTrue((stage / "workspace/.agents/hooks.json").is_file())
            self.assertEqual(a.events(), [])
            a.close()
            self.assertTrue(cli.exists())
            self.assertFalse((stage / "codex").exists())
            self.assertFalse((stage / host.CODEX_HOST).exists())

    def test_codex_devbox_stages_and_hashes_pair(self):
        login = self.root / "login"
        login.touch()
        stage = self.root / "stage"
        stage.mkdir()
        a = create_adapter("codex", config={"credential_path": login}, stage=stage, logs=self.root)
        self.addCleanup(a.close)
        sources = {}

        def docker(cmd, **kwargs):
            if "cat" in cmd:
                path = Path(cmd[-1])
                self.assertEqual(path.parent, Path(host.CODEX_IN_BOX).parent)
                kwargs["stdout"].write(path.name.encode())
                sources[path.name] = hashlib.sha256(path.name.encode()).hexdigest()
            return subprocess.CompletedProcess(cmd, 0)

        with (
            patch("subprocess.check_output", return_value="true sha256:fixture"),
            patch("subprocess.run", side_effect=docker),
            patch.object(host, "_probe_codex"),
        ):
            a.prepare()
        info = json.loads((self.root / "adapter.json").read_text())
        self.assertEqual(set(sources), {"codex", "codex-code-mode-host"})
        self.assertEqual(info["executables_sha256"], sources)
        self.assertEqual(info["entrypoint_sha256"], sources["codex"])
        self.assertEqual(info["tool_preflight"], "passed")
        for program in sources:
            self.assertEqual((stage / program).stat().st_mode & 0o777, 0o555)

    def test_codex_preflight_rejects_unusable_host_before_launch(self):
        cli, sidecar = self.root / "codex", self.root / host.CODEX_HOST
        cli.write_text("native")
        cli.chmod(0o755)
        config = {"credential_path": cli, "binary": cli}
        with patch("subprocess.check_output", return_value="true sha256:fixture"):
            for data, mode in ((None, 0), ("", 0o755), ("native", 0o644)):
                if data is not None:
                    sidecar.write_text(data)
                    sidecar.chmod(mode)
                with self.assertRaisesRegex(FileNotFoundError, host.CODEX_HOST):
                    preflight("codex", config)
            with patch(
                "subprocess.run", side_effect=[subprocess.CompletedProcess([], n) for n in (0, 1)]
            ):
                with self.assertRaisesRegex(FileNotFoundError, host.CODEX_HOST):
                    preflight("codex", {"credential_path": cli})

    def test_codex_offline_discovery(self):
        run = subprocess.run
        args = (self.root, "fixture", "test-probe")

        def local_probe(cmd, **kwargs):
            self.assertIn("--network=none", cmd)
            self.assertNotIn("/run/login", " ".join(cmd))
            self.assertIn("codex-code-mode-host --listen stdio", cmd[-1])
            self.assertNotIn("tools/call", kwargs["input"])
            return run([sys.executable, "-I", "-B", mcp_stdio.__file__], **kwargs)

        with patch("subprocess.run", side_effect=local_probe):
            host._probe_codex(*args)
        for bad in (
            "",
            "not JSON",
            '{"id":1,"result":{"capabilities":{"tools":{}}}}\n{"id":2,"result":{"tools":[]}}',
        ):
            with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, bad)):
                with self.assertRaisesRegex(RuntimeError, "MCP"):
                    host._probe_codex(*args)
        with patch("subprocess.run", side_effect=subprocess.CalledProcessError(22, [])):
            with self.assertRaisesRegex(RuntimeError, "code_mode_host_unavailable"):
                host._probe_codex(*args)
        with (
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("docker", 20)),
            patch.object(host, "_remove_container") as remove,
            self.assertRaisesRegex(RuntimeError, "timed out"),
        ):
            host._probe_codex(*args)
        remove.assert_called_once_with("test-probe")

    def test_mcp_ready_only_after_listing(self):
        marker = self.root / "ready"
        raw = json.dumps({"id": 1, "method": "tools/list"}).encode()
        init = json.dumps({"id": 0, "method": "initialize"}).encode()
        cmd = [sys.executable, "-I", "-B", mcp_stdio.__file__, str(marker), str(client.now() + 10**10)]
        subprocess.check_output(cmd, input=init)
        self.assertFalse(marker.exists())
        done = threading.Event()
        with patch.object(client, "emit") as emit:
            client.watch_mcp(marker, done, timeout=0)
            emit.assert_called_once_with(
                "adapter_error", reason="gethere_mcp_unavailable", source="startup"
            )
        subprocess.check_output(cmd, input=raw)
        self.assertTrue(marker.is_file())
        with patch.object(client, "emit") as emit:
            client.watch_mcp(marker, done)
            emit.assert_called_once_with("ready")

    def test_all_clients_share_the_mcp_gate(self):
        def check(name, expected):
            home = self.root / f"{name}-{expected}"
            home.mkdir()
            marker = home / "ready"
            output = io.StringIO()

            def finish():
                if expected == "ready":
                    marker.touch()
                elif expected == "service_error" and name == "agy":
                    (home / ".gemini/antigravity-cli/cli.log").write_text(
                        "E1229 11:02:09.918685 658 machine_generate.go:599] error: HTTP 429\n"
                    )
                return 0

            with (
                patch.object(client.Path, "home", return_value=home),
                patch.object(client, "MCP_READY", marker),
                patch.object(client.os, "umask"),
                patch.dict(client.os.environ, {"RUST_LOG": "warn"}),
                patch.object(sys, "path", sys.path.copy()),
                patch.dict(sys.modules, {"route": route}),
                patch.object(route, "open_route", return_value=Mock(server_port=1234, ticket="mock")),
                patch.object(client.sp, "Popen") as popen,
                contextlib.redirect_stdout(output),
            ):
                child = popen.return_value.__enter__.return_value
                child.wait.side_effect = finish
                child.stdout = []
                child.stderr = io.BytesIO()
                if expected == "service_error" and name != "agy":
                    child.stdout = [b'{"type":"error","message":"HTTP 429"}']
                deadline = client.now() + 60 * 10**9
                client.main(host.cli_name(name), "fixture", deadline, 60, "sample")

            cmd = popen.call_args.args[0]
            self.assertEqual(cmd[-1], "sample")
            options = popen.call_args.kwargs
            if name == "codex":
                self.assertIn(str(marker), " ".join(cmd))
                self.assertIn(str(deadline), " ".join(cmd))
                self.assertIn("tool_timeout_sec=60", " ".join(cmd))
                self.assertIn("--ephemeral", cmd)
                self.assertIn("otel.log_user_prompt=false", cmd)
                self.assertEqual(options["env"]["RUST_LOG"], "error,codex_otel.trace_safe=info")
                self.assertEqual(options["stderr"], subprocess.PIPE)
            elif name in host.CLAUDE_MODELS:
                self.assertNotIn("RUST_LOG", options["env"])
                data = json.loads(cmd[cmd.index("--mcp-config") + 1])
                self.assertEqual(data["mcpServers"]["gethere"]["args"][-2:], [str(marker), str(deadline)])
            else:
                self.assertEqual(options["env"]["RUST_LOG"], "warn")
                self.assertEqual(options["stderr"], subprocess.STDOUT)
                cfg = ".dsh/gethere.patch.json" if name == "dsh" else ".gemini/config/mcp_config.json"
                data = json.loads((home / cfg).read_text())
                if name == "agy":
                    mcp = data["mcpServers"]["gethere"]
                    self.assertEqual(mcp["timeoutSeconds"], 60)
                else:
                    mcp = next(row["insert"][0]["config"] for row in data if "insert" in row)
                    self.assertEqual(mcp["toolCallTimeoutMs"], 60_000)
                self.assertEqual(mcp["args"][-2:], [str(marker), str(deadline)])
            adapter = create_adapter(name, config={}, stage=home, logs=home)
            adapter.proc = Mock(stdout=io.BytesIO(output.getvalue().encode()))
            adapter._pump()
            self.assertEqual(adapter.tools_ready, expected == "ready")
            events = [e for e in adapter.events() if e["kind"] != "exit"]
            self.assertEqual([e["kind"] for e in events], [expected])
            if expected == "adapter_error":
                self.assertEqual(events[0]["reason"], "cli_not_ready")

        for name in host.DEFAULT_MODELS:
            for expected in ("ready", "adapter_error", "service_error"):
                with self.subTest(name=name, expected=expected):
                    check(name, expected)

    def test_prompt_and_enabled_tools(self):
        prompt = "Complete the Minecraft advancement “Hot Stuff”."
        codex = client.codex_command(host.DEFAULT_MODELS["codex"], prompt, 10800, 123456789)
        agy = client.agy_command(host.DEFAULT_MODELS["agy"], prompt, 10800)
        self.assertNotIn("model_reasoning_effort", " ".join(codex))
        cfg = next(arg for arg in codex if arg.startswith("mcp_servers.gethere="))
        server = tomllib.loads(cfg)["mcp_servers"]["gethere"]
        self.assertEqual(server["tool_timeout_sec"], 10800)
        self.assertEqual(server["args"][-2:], [str(client.MCP_READY), "123456789"])
        self.assertNotIn("--effort", agy)
        self.assertEqual(agy[agy.index("--model") + 1], "gemini-4-neon")
        for cmd in [codex, agy]:
            self.assertEqual(cmd[-1], prompt)
            self.assertFalse(any("F3" in arg or "mine_iron" in arg for arg in cmd))
        profile = make_config(
            self.root / "dsh",
            "m",
            "http://127.0.0.1:1234",
            Path("/bridge/mcp_stdio.py"),
            budget_s=10800,
            deadline_ns=123456789,
            ready_marker=self.root / "ready",
        )
        rows = json.loads(profile.read_text())
        self.assertEqual(
            next(x["config"]["allow"] for x in rows if x.get("id") == "tool-registry-native"),
            ["mcp__gethere__console", "todo_write", "get_goal", "create_goal", "update_goal"],
        )
        self.assertTrue(next(x["disabled"] for x in rows if x.get("id") == "tool-bash"))
        for key in (
            "maxTokens",
            "contextWindow",
            "effort",
            "agent-loop",
            "system-prompt",
            "compaction-basic",
            "repeat-tool-reminder",
            "retryPolicy",
            "imagePixelBudget",
        ):
            self.assertNotIn(key, profile.read_text())
        req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        raw = subprocess.check_output(
            [sys.executable, "-I", "-B", mcp_stdio.__file__], input=json.dumps(req).encode() + b"\n"
        )
        tools = json.loads(raw)["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["console"])
        self.assertNotIn("F3", str(tools))

    def test_dsh_optional_deployment_limits(self):
        opts = {"context_window": 300000, "max_output_tokens": 64000}
        self.assertEqual(host._dsh_limits({}), {})
        for bad in (0, -1, 0.5, True, "8192", 300000):
            with self.assertRaises(ValueError):
                host._dsh_limits(dict(opts, max_output_tokens=bad))
        args = host._base_cmd(
            "dsh",
            opts,
            self.root,
            "cli",
            "image",
            {"cli": self.root, "login": self.root / "login"},
            "box",
        )
        raw = next(x.split("=", 1)[1] for x in args if x.startswith("GETHERE_DSH_LIMITS="))
        profile = make_config(
            self.root / "dsh",
            "m",
            "http://127.0.0.1:1234",
            Path("/bridge/mcp_stdio.py"),
            budget_s=10800,
            deadline_ns=123456789,
            ready_marker=self.root / "ready",
            **json.loads(raw),
        )
        rows = json.loads(profile.read_text())
        cfg = next(x["config"] for x in rows if x.get("id") == "llm-deepseek")
        self.assertEqual(cfg["models"][0]["contextWindow"], 300000)
        self.assertEqual(cfg["models"][0]["maxTokens"], 64000)
        summary = next(x["config"] for x in rows if x.get("id") == "compaction-basic")
        self.assertEqual(summary, {"maxTokens": 64000})

    def test_cli_redaction_and_retry_detection(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            client.agy_trace(
                "I1229 11:02:09.918685 658 machine_generate.go:599] failed: stream idle timeout"
            )
            client.agy_trace(
                "E1229 11:02:09.918685 658 client.go:155] play.googleapis.com/log tls: bad record MAC"
            )
            client.cli_line("codex", b'{"type":"error","message":"Reconnecting... 1/5"}')
            client.cli_line(
                "codex", b'{"type":"turn.completed","usage":{"input_tokens":333,"secret":77}}'
            )
            client.cli_line(
                "codex", b'{"type":"item.completed","item":{"type":"agent_message","text":"secret"}}'
            )
            client.cli_line(
                "agy", b'{"event":"step_update","step_update":{"text":"secret","step_index":2}}'
            )
            client.cli_line("dsh", b'{"type":"error","message":"invalid setting secret"}')
            for kind in ("max-tokens", "completed", "secret"):
                record = {"type": "final", "reason": {"kind": kind}, "text": "secret"}
                client.cli_line("dsh", json.dumps(record).encode())
        buf = output.getvalue()
        self.assertNotIn("secret", buf)
        events = [json.loads(s) for s in buf.splitlines()]
        self.assertEqual(
            [x["reason"] for x in events if x["kind"] == "service_error"], ["timeout", "transport"]
        )
        self.assertEqual(events[2]["usage"], {"input_tokens": 333})
        self.assertEqual(
            [e.get("stop_reason") for e in events if e.get("state") == "final"],
            ["max-tokens", "completed", None],
        )
        self.assertTrue(all(x["host_mono_ns"] > 0 for x in events))

    def test_codex_usage_per_response_is_distinct_from_turn_summary(self):
        prefix = (
            b"2026-12-30T01:02:59.436060Z  INFO codex_otel.trace_safe: "
            b'event.name="codex.sse_event" event.kind=response.completed '
        )
        warmup = prefix + b"input_token_count=0 output_token_count=0 cached_token_count=0\n"
        row = (
            prefix + b"input_token_count=1424 output_token_count=117 cached_token_count=512 "
            b"cache_write_token_count=0 reasoning_token_count=22 tool_token_count=1541 "
            b"ttft_ms=42 conversation.id=secret\n"
        )
        noise = row.replace(b"trace_safe", b"unrelated") + prefix + b"duration_ms=42\n"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            client.codex_diagnostics(io.BytesIO(noise + warmup + row + row))
            client.cli_line(
                "codex",
                b'{"type":"turn.completed","usage":{"input_tokens":2848,"output_tokens":234}}',
            )
        self.assertNotIn("secret", output.getvalue())
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([e["kind"] for e in events], ["usage", "usage", "turn"])
        self.assertEqual([e["request_id"] for e in events[:2]], [1, 2])
        for event in events[:2]:
            self.assertEqual(event["source"], "response.completed")
            self.assertEqual(
                event["usage"],
                {
                    "input_tokens": 1424,
                    "output_tokens": 117,
                    "cached_input_tokens": 512,
                    "cache_write_input_tokens": 0,
                    "reasoning_output_tokens": 22,
                },
            )
        self.assertEqual(events[2]["state"], "end")
        self.assertEqual(events[2]["usage"], {"input_tokens": 2848, "output_tokens": 234})

    def test_codex_startup_and_service_errors_are_redacted(self):
        missing = "failed to spawn code-mode host /secret/codex-code-mode-host: not found"
        mcp = "MCP client for `gethere` failed to start: connection reset (secret)"
        host_error = "code_mode_host_unavailable"
        mcp_error = "gethere_mcp_unavailable"

        def item(message):
            return {"type": "item.completed", "item": {"type": "error", "message": message}}

        cases = [
            (item("Code Mode is unavailable because " + missing), "adapter_error", host_error),
            ("ERROR codex_core::tools::router: error=" + missing, "adapter_error", host_error),
            ({"type": "turn.failed", "error": {"message": mcp}}, "adapter_error", mcp_error),
            ({"type": "error", "message": mcp}, "adapter_error", mcp_error),
            (item("401 Unauthorized"), "service_error", "authentication"),
            (item("HTTP 403"), "service_error", "authentication"),
            (item("HTTP 400: invalid request"), "service_error", "configuration"),
            (item("status code: 404"), "service_error", "configuration"),
            (item("HTTP 422"), "service_error", "configuration"),
            (item("HTTP 429"), "service_error", "rate_limit"),
            (item("stream disconnected"), "service_error", "transport"),
            (item("unrecognized issue"), "cli_error", "codex_item_error"),
        ]
        for record, kind, reason in cases:
            with self.subTest(record=record), patch.object(client, "emit") as emit:
                raw = json.dumps(record) if isinstance(record, dict) else record
                client.cli_line("codex", raw.encode())
                emit.assert_called_once_with(kind, reason=reason, source="cli")

    def test_codex_tool_outputs_and_replies_are_not_diagnostics(self):
        text = "Code Mode is unavailable. HTTP 401. secret"
        tool = dict(type="mcp_tool_call", server="gethere", tool="console", result=text)
        with patch.object(client, "emit") as emit:
            for item in ({"type": "agent_message", "text": text}, tool):
                raw = json.dumps({"type": "item.completed", "item": item})
                client.cli_line("codex", raw.encode())
            emit.assert_called_once_with("tool", state="end")

    def test_codex_clean_exit_cannot_hide_broken_host(self):
        # Reproduce a CLI that reports a fatal tool error yet returns status 0.
        message = (
            "Code Mode is unavailable because failed to spawn code-mode host "
            "/bridge/codex-code-mode-host: host executable was not found."
        )
        record = {"type": "item.completed", "item": {"type": "error", "message": message}}
        out = io.StringIO()
        with (
            patch.object(client.Path, "home", return_value=self.root),
            patch.object(client, "MCP_READY", self.root / "ready"),
            patch.object(client.os, "umask"),
            patch.object(client.sp, "Popen") as popen,
            contextlib.redirect_stdout(out),
        ):
            child = popen.return_value.__enter__.return_value
            child.stderr = io.BytesIO()
            child.stdout = [json.dumps(record).encode()]
            child.wait.return_value = 0
            rc = client.main("codex", "fixture", client.now() + int(5e9), 5, "sample")
        self.assertEqual(rc, 0)
        self.assertNotIn(message, out.getvalue())
        a = create_adapter("codex", config={}, stage=self.root, logs=self.root)
        a.proc = Mock(stdout=io.BytesIO(out.getvalue().encode()))
        a._pump()
        events = a.events()
        self.assertEqual([e["kind"] for e in events], ["adapter_error", "exit"])
        self.assertEqual(events[0]["reason"], "code_mode_host_unavailable")

    def test_dsh_https_origins_and_trust(self):
        login = self.root / "login"
        ca = self.root / "custom-ca.pem"

        def credentials(url):
            settings = {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_AUTH_TOKEN": "fixture"}
            login.write_text(json.dumps({"env": settings}))
            return route.credentials(login, ca)

        hostname, port, token, ctx = credentials("https://model.invalid/")
        self.assertEqual((hostname, port, token), ("model.invalid", 443, "fixture"))
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        ca.touch()
        with patch.object(ssl, "create_default_context") as create:
            self.assertEqual(credentials("https://model.invalid:8443")[1], 8443)
            create.assert_called_once_with(cafile=ca)
        for url in (
            "http://model.invalid",
            "https://model.invalid:0",
            "https://model.invalid:65536",
            "https://user:pass@model.invalid",
            "https://model.invalid/v1",
            "https://model.invalid?x=1",
            "https://model.invalid#fragment",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                credentials(url)

    def test_dsh_startup_failure_releases_gateway(self):
        server = Mock(server_port=1234, ticket="local")
        with (
            patch.object(client.Path, "home", return_value=self.root),
            patch.object(client.os, "umask"),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, {"route": route}),
            patch.object(route, "open_route", return_value=server),
            patch.dict(client.os.environ, {"GETHERE_DSH_LIMITS": "invalid"}),
            patch.object(client.sp, "Popen") as popen,
            self.assertRaises(ValueError),
        ):
            client.main("dsh", "fixture", client.now() + 10**10, 10, "sample")
        popen.assert_not_called()
        server.done.set.assert_called_once()
        server.shutdown.assert_called_once()
        server.server_close.assert_called_once()

    def test_dsh_local_broken_pipe_is_not_an_upstream_error(self):
        gate = route.Gate.__new__(route.Gate)
        gate.server = Mock(deadline=route.now() + 10**10, done=threading.Event())
        gate.wfile = Mock()
        gate.wfile.write.side_effect = BrokenPipeError("secret")
        self.assertFalse(gate.forward(b"secret"))
        gate.server.emit.assert_called_once_with(
            "adapter_error", reason="cli_disconnected", source="route"
        )
        gate.server.done.set()
        self.assertFalse(gate.forward(b"secret"))
        gate.server.emit.assert_called_once()

    def test_dsh_gateway_local_fake_provider(self):
        events = []

        def event(kind, **fields):
            events.append({"kind": kind, **fields})

        fake = io.BytesIO(
            b'data: {"type":"message_delta","delta":{"stop_reason":"max_tokens",'
            b'"stop_sequence":"secret"},"usage":{"output_tokens":8192}}\n\n'
            b'event: message_stop\ndata: {"type":"message_stop"}\n\n'
        )
        fake.status = 200
        fake.getheader = lambda *args: "text/event-stream"
        plain = io.BytesIO(b'{"type":"message","stop_reason":"secret"}')
        plain.status = 200
        plain.getheader = lambda *args: "application/json"
        trunc = io.BytesIO(b'data: {"type":"content_block_delta"}\n')
        trunc.status, trunc.getheader = 200, fake.getheader
        quota = io.BytesIO()
        quota.status = 429
        bad_gateway = io.BytesIO(b"secret upstream error")
        bad_gateway.status = 502
        with (
            patch.object(route, "credentials", return_value=("mock.invalid", 8443, "secret", None)),
            patch.object(route.http.client, "HTTPSConnection") as upstream,
        ):
            upstream.return_value.getresponse.side_effect = [
                fake,
                plain,
                trunc,
                quota,
                bad_gateway,
                TimeoutError(),
                ConnectionResetError("secret"),
            ]
            server = route.open_route(route.now() + 10800 * 10**9, "model", event)
            with server:
                try:
                    for idx, status in enumerate((200, 200, 200, 429, 502, 502, 502)):
                        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                        req = {
                            "model": "model",
                            "stream": idx != 1,
                            "max_tokens": (8192, 256000)[idx] if idx < 2 else "secret",
                            "tools": [
                                {"name": "mcp__gethere__console"},
                                {"name": "bash"},
                                {"name": "todo_write"},
                            ],
                        }
                        c.request("POST", "/v1/messages", json.dumps(req), {"x-api-key": server.ticket})
                        res = c.getresponse()
                        body = res.read()
                        self.assertEqual(res.status, status)
                        c.close()
                        if idx == 1:
                            forwarded = json.loads(
                                upstream.return_value.request.call_args.kwargs["body"]
                            )
                            self.assertEqual(forwarded["max_tokens"], 256000)
                            self.assertFalse(any(e["kind"] == "service_error" for e in events))
                        if status == 502:
                            self.assertNotIn(b"secret", body)
                    self.assertEqual(upstream.call_args.args, ("mock.invalid", 8443))
                    self.assertAlmostEqual(upstream.call_args.kwargs["timeout"], 10800, delta=5)
                    forwarded = json.loads(upstream.return_value.request.call_args.kwargs["body"])
                    self.assertEqual(
                        forwarded["tools"], [{"name": "mcp__gethere__console"}, {"name": "todo_write"}]
                    )
                finally:
                    server.shutdown()
        self.assertNotIn("secret", str(events))
        requests = [e for e in events if e["kind"] == "request"]
        responses = [e for e in events if e["kind"] == "response"]
        self.assertEqual([e["max_tokens"] for e in requests[:3]], [8192, 256000, None])
        self.assertEqual([e["stop_reason"] for e in responses[:2]], ["max_tokens", None])
        self.assertTrue(responses[0]["complete"])
        self.assertEqual(responses[0]["usage"]["output_tokens"], 8192)
        self.assertEqual(
            [x["reason"] for x in events if x["kind"] == "service_error"],
            ["stream_incomplete", "http_429", "http_502", "TimeoutError", "ConnectionResetError"],
        )

    def test_smoke_reuses_counter_and_ignores_instructions(self):
        # Execute only the fixture's own fixed script in an empty temporary directory.
        def stub(args, path):
            self.assertTrue(args["screen"])
            self.assertNotIn("not-forwarded", args["command"])
            out = subprocess.check_output(["/bin/sh", "-c", args["command"]], cwd=self.root, text=True)
            return {
                "content": [
                    {"type": "text", "text": "exit 0\n" + out},
                    {"type": "image", "data": "test"},
                ]
            }

        with patch("gethere.adapters.smoke.call", side_effect=stub):
            for value in (1, 2):
                a = create_adapter("smoke", config={}, stage=self.root, logs=self.root)
                a.prepare()
                a.start(prompt="not-forwarded", deadline_ns=client.now() + 5_000_000_000, budget_s=5)
                try:
                    for _ in range(100):
                        e = a.events()
                        if e:
                            break
                        time.sleep(0.025)
                    self.assertEqual(e[0]["kind"], "smoke_result")
                    self.assertEqual(e[0]["value"], value)
                finally:
                    a.close()

    def test_native_process_capture_with_fake_launcher(self):
        stage = self.root / "stage"
        stage.mkdir()
        bridge = socket.socket(socket.AF_UNIX)
        self.addCleanup(bridge.close)
        bridge.bind(str(stage / "io.sock"))
        a = create_adapter("agy", config={}, stage=stage, logs=self.root)
        # Replace the entire launcher. This subprocess cannot contact a provider.
        a.cmd = [
            sys.executable,
            "-I",
            "-c",
            """import json
print("diagnostic discarded")
for k in ("ready", "request", "service_error", "exit"):
    print(json.dumps({"kind": k, "host_mono_ns": 1}))
""",
        ]
        try:
            a.start(prompt="sample", budget_s=5, deadline_ns=client.now() + int(5e9))
            a.proc.wait(timeout=2)
            a.reader.join(2)
            self.assertEqual(a.poll(), 0)
            self.assertEqual(
                [r["kind"] for r in a.events()], ["ready", "request", "service_error", "exit"]
            )
            self.assertEqual(a.events(), [])
        finally:
            a.close()

    def test_guard_no_model_side_shell_or_native_files(self):
        for name, allowed in [("run_command", False), ("view_file", False), ("call_mcp_tool", True)]:
            inp = json.dumps({"toolCall": {"name": name}}).encode()
            result = subprocess.check_output(
                [sys.executable, "-I", "-B", host.SRC / "gate.py"], input=inp
            )
            self.assertEqual(json.loads(result).get("decision") != "deny", allowed)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            client.cli_line("codex", b'{"type":"item.started","item":{"type":"command_execution"}}')
            client.cli_line("dsh", b'{"type":"tool_result","error":"code generated 429 errors"}')
        self.assertEqual(
            [json.loads(line)["kind"] for line in output.getvalue().splitlines()],
            ["protocol_error", "tool"],
        )
