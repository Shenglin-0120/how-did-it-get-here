"""Claude Code contract fixtures. No executable, authentication or upstream required."""

import http.client
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from gethere.adapters import client, host, route
from gethere.usage import TokenMeter


def events(*records):
    output = io.StringIO()
    with redirect_stdout(output):
        for record in records:
            client.cli_line("claude", json.dumps(record).encode())
    return [json.loads(line) for line in output.getvalue().splitlines()]


class TestClaudeClient(unittest.TestCase):
    def test_isolated_command_and_gateway(self):
        prompt = "Complete the Minecraft advancement “Hot Stuff”."
        model = "test-provider/model"
        gate = Mock(server_port=12345, ticket="temporary-token")
        settings = {
            "HOME": "/tmp/fixture",
            "GETHERE_CLI": "/opt/fixture/claude",
            "GETHERE_LOGIN": "/private/login",
            "GETHERE_CA": "/private/ca",
            "ANTHROPIC_AUTH_TOKEN": "must-not-pass",
            "CLAUDE_CODE_EFFORT_LEVEL": "must-not-pass",
            "HTTPS_PROXY": "must-not-pass",
        }
        with (
            patch.dict(os.environ, settings, clear=True),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, {"route": route}),
            patch.object(route, "open_route", return_value=gate) as start,
            patch.object(client, "watch_mcp"),
            ExitStack() as cleanup,
        ):
            cmd, env = client.prepare("claude", model, 999, 10800, prompt, cleanup)
        start.assert_called_once_with(
            999,
            model,
            client.emit,
            login=Path("/private/login"),
            ca=Path("/private/ca"),
            claude=True,
        )
        gate.done.set.assert_called_once()
        gate.shutdown.assert_called_once()
        gate.server_close.assert_called_once()
        self.assertEqual(cmd[0], settings["GETHERE_CLI"])
        self.assertEqual(cmd[-2:], ["-p", prompt])
        self.assertIn("--bare", cmd)
        self.assertIn("--strict-mcp-config", cmd)
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(cmd[cmd.index("--model") + 1], model)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "mcp__gethere__console")
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
        self.assertFalse({"--effort", "--max-turns", "--append-system-prompt"} & set(cmd))
        servers = json.loads(cmd[cmd.index("--mcp-config") + 1])["mcpServers"]
        self.assertEqual(list(servers), ["gethere"])
        self.assertEqual(servers["gethere"]["args"], client.mcp_args(999))
        self.assertEqual(env["MCP_TOOL_TIMEOUT"], "10800000")
        self.assertEqual(env["ANTHROPIC_API_KEY"], gate.ticket)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:12345")
        self.assertNotIn(gate.ticket, str(cmd))
        self.assertNotIn("must-not-pass", str(env))
        for key in ("GETHERE_LOGIN", "GETHERE_CA"):
            self.assertNotIn(settings[key], str((cmd, env)))

    def test_only_one_summary_and_no_content(self):
        counts = dict(input_tokens=8, cache_read_input_tokens=2, output_tokens=4)
        tool = dict(type="tool_use", name=client.CONSOLE, input={"command": "secret"})
        result = dict(type="tool_result", is_error=True, content="HTTP 429 secret")
        rows = events(
            dict(type="system", subtype="init", tools=[client.CONSOLE]),
            dict(type="assistant", message=dict(content=[tool], usage=counts)),
            dict(type="user", message=dict(content=[result])),
            dict(type="stream_event", event={"usage": counts}),
            dict(type="assistant", message=dict(content=[{"text": "secret"}], usage=counts)),
            dict(type="result", subtype="success", usage=dict(counts, id="secret")),
        )
        self.assertEqual(
            [(r["kind"], r["state"]) for r in rows],
            [("turn", "start"), ("tool", "start"), ("tool", "end"), ("turn", "end")],
        )
        self.assertEqual([r["usage"] for r in rows if "usage" in r], [counts])
        self.assertNotIn("secret", str(rows))

    def test_protocol_and_service_errors(self):
        tool = {"type": "tool_use", "name": "Bash", "input": {"command": "secret"}}
        rows = events(
            dict(type="system", subtype="init", tools=[]),
            dict(type="system", subtype="init", tools=[client.CONSOLE, "Bash"]),
            dict(type="assistant", message={"content": [tool]}),
            dict(type="system", subtype="api_retry", error="secret"),
            dict(type="rate_limit_event", rate_limit_info={"status": "allowed_warning"}),
            dict(type="rate_limit_event", rate_limit_info={"status": "rejected"}),
            dict(type="result", subtype="success", api_error_status=503, is_error=True),
            dict(type="result", subtype="error_during_execution", errors=["secret"]),
        )
        self.assertEqual(
            [r["kind"] for r in rows if r["kind"] != "turn"],
            [
                "adapter_error",
                "protocol_error",
                "protocol_error",
                "service_error",
                "service_error",
                "service_error",
                "cli_error",
            ],
        )
        self.assertNotIn("secret", str(rows))

    def test_two_profiles_keep_distinct_endpoints_and_usage(self):
        for agent, model in host.CLAUDE_MODELS.items():
            meter = TokenMeter(agent)
            counts = dict(
                input_tokens=5,
                cache_read_input_tokens=3,
                cache_creation_input_tokens=1,
                output_tokens=4,
            )
            meter.observe("request", {"request_id": 1})
            meter.observe("response", dict(request_id=1, complete=True, usage=counts))
            meter.observe("turn", dict(state="end", usage=counts))
            self.assertEqual(meter.summary()["coverage"], "reconciled")
            self.assertEqual(meter.summary()["total_tokens"], 13)
            self.assertEqual(host._options(agent, {})[0], model)
            self.assertEqual(host.cli_name(agent), "claude")
        self.assertNotEqual(host.LOGINS["ds1214_cc"], host.LOGINS["qwen4_cc"])
        for bad in ("", "-p", "/model", "../name", "model/name/other", "M KEY"):
            with self.assertRaises(ValueError):
                host._options("qwen4_cc", {"model": bad})

    def test_loopback_is_local_and_tokenless(self):
        with tempfile.TemporaryDirectory() as td:
            login = Path(td) / "login"
            for origin, token in (
                ("http://example.org:1234", ""),
                ("http://127.0.0.1:1234", "key"),
            ):
                login.write_text(
                    json.dumps({"env": dict(ANTHROPIC_BASE_URL=origin, ANTHROPIC_AUTH_TOKEN=token)})
                )
                with self.assertRaises(ValueError):
                    route.credentials(login, claude=True)
            login.write_text(json.dumps({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:1234"}}))
            self.assertEqual(route.credentials(login, claude=True), ("127.0.0.1", 1234, "", None))

    def test_messages_relay_pins_model_and_keeps_full_image_history(self):
        model = host.CLAUDE_MODELS["qwen4_cc"]
        emitted = []

        def emit(kind, **data):
            emitted.append((kind, data))

        with (
            patch.object(route, "credentials", return_value=("test.invalid", 443, "secret", None)),
            patch.object(route.http.client, "HTTPSConnection") as upstream,
            route.open_route(route.now() + 10**10, model, emit, claude=True) as relay,
        ):
            response = io.BytesIO(b'{"type":"message","stop_reason":"end_turn"}')
            response.status = 200
            response.getheader = lambda *args: "application/json"
            upstream.return_value.getresponse.return_value = response
            try:
                for name, status in (("other", 400), (model, 200)):
                    body = dict(
                        model=name,
                        tools=[{"name": client.CONSOLE}, {"name": "Bash"}],
                        messages=[{"role": "user", "content": [{"type": "image"}] * 5}],
                    )
                    conn = http.client.HTTPConnection("127.0.0.1", relay.server_port, timeout=3)
                    conn.request(
                        "POST", "/v1/messages", json.dumps(body), {"x-api-key": relay.ticket}
                    )
                    reply = conn.getresponse()
                    reply.read()
                    conn.close()
                    self.assertEqual(reply.status, status)
            finally:
                relay.shutdown()
            upstream.return_value.request.assert_called_once()
            sent = json.loads(upstream.return_value.request.call_args.kwargs["body"])
            self.assertEqual(sent, dict(body, tools=[{"name": client.CONSOLE}]))
            self.assertEqual(emitted[0], ("protocol_error", {"reason": "unexpected_model"}))
            self.assertEqual(emitted[1][1]["images"], 5)
            self.assertNotIn("secret", str(emitted))
