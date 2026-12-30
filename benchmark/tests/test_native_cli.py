"""Offline stand-ins for each CLI, with the real client, MCP and event reader."""

import contextlib
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from gethere.adapters import client, host, native

FAKE = r"""
import json, os, subprocess, sys, tomllib
from pathlib import Path

home = Path.home()
assert Path.cwd().name == "workspace"
if sys.platform == "linux" and Path.cwd().parent.stat().st_uid == 0:
    assert os.geteuid() == os.getegid() != 0 and not os.getgroups()
    assert os.umask(0o077) == 0o077
    assert not os.access(Path.cwd().parent, os.R_OK)
    assert not os.access(Path.cwd().parent, os.W_OK)
    for p in (home, Path(os.environ["TMPDIR"])):
        assert p.stat().st_uid == os.geteuid() and p.stat().st_mode & 0o777 == 0o700
assert "UNRELATED_SECRET" not in os.environ
assert "GETHERE_LOGIN" not in os.environ
if "--version" in sys.argv or "--listen" in sys.argv:
    assert "HTTPS_PROXY" not in os.environ
    raise SystemExit(0)
assert sys.argv[-1] == "fixture only"
name = Path(sys.argv[0]).name
if name == "codex":
    config = next(x for x in sys.argv if x.startswith("mcp_servers."))
    tool = tomllib.loads(config)["mcp_servers"]["gethere"]
    login = home / ".codex/auth.json"
elif name == "agy":
    tool = json.loads((home / ".gemini/config/mcp_config.json").read_text())["mcpServers"]["gethere"]
    assert tool["enabledTools"] == ["console"]
    login = home / ".gemini/antigravity-cli/antigravity-oauth-token-unified"
elif name.endswith("_cc"):
    assert "--bare" in sys.argv and sys.argv[sys.argv.index("--tools")+1] == ""
    assert os.environ["ANTHROPIC_BASE_URL"].startswith("http://127.0.0.1:")
    assert len(os.environ["ANTHROPIC_API_KEY"]) == 56
    assert "HTTPS_PROXY" not in os.environ
    tool = json.loads(sys.argv[sys.argv.index("--mcp-config")+1])["mcpServers"]["gethere"]
else:
    assert name == "node" and "HTTPS_PROXY" not in os.environ
    assert Path(sys.argv[1]).read_text() == "offline fixture"
    assert os.environ["DEEPSEEK_BASE_URL"].startswith("http://127.0.0.1:")
    overlay = Path(sys.argv[sys.argv.index("--patch")+1])
    rows = json.loads(overlay.read_text())
    tool = next(x["insert"][0]["config"] for x in rows if "insert" in x)
    assert tool["toolCallTimeoutMs"] == 60000
if name in ("codex", "agy"):
    assert os.environ["HTTPS_PROXY"] == "http://127.0.0.1:1234"
    assert login.is_symlink() and login.read_bytes()
    assert login.stat().st_mode & 0o222 == 0
requests = [
    {"id": 1, "method": "tools/list"},
    {"id": 2, "method": "tools/call", "params": {"name": "console", "arguments": {}}},
]
wire = "".join(json.dumps(r) + "\n" for r in requests)
out = subprocess.check_output([tool["command"], *tool["args"]], text=True, input=wire)
listing, reply = map(json.loads, out.splitlines())
assert [t["name"] for t in listing["result"]["tools"]] == ["console"]
assert reply["result"]["content"][0]["text"] == "simulated"
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 7}}))
"""


class NativeCLITests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        self.root.chmod(0o711)
        self.stages = self.root / "stage"
        self.stages.mkdir()
        self.stages.chmod(0o711)
        self.uid = os.geteuid() or 63173
        stack.enter_context(patch.dict(os.environ, UNRELATED_SECRET="do-not-forward"))
        if os.geteuid():
            # Non-root development hosts exercise the actual processes without switching UID.
            stack.enter_context(patch.object(native, "_check_stage"))
            stack.enter_context(patch.object(os, "chown"))
            stack.enter_context(patch.object(os, "fchown"))
            private = native._private
            stack.enter_context(
                patch.object(native, "_private", lambda s, u, d: private(s, u, "/tmp"))
            )
            popen = subprocess.Popen

            def launch(cmd, **kw):
                self.assertEqual(kw.pop("user"), self.uid)
                self.assertEqual(kw.pop("group"), self.uid)
                self.assertEqual(kw.pop("extra_groups"), [])
                self.assertTrue(kw["start_new_session"])
                self.assertNotEqual(str(cmd[0]), "docker")
                return popen(cmd, **kw)

            stack.enter_context(patch.object(subprocess, "Popen", launch))

    def fixture(self, name):
        stage, logs = self.stages / ("trial " + name), self.root / ("logs-" + name)
        stage.mkdir()
        stage.chmod(0o711)
        logs.mkdir(mode=0o700)
        login = self.root / (name + "-login")
        data = {"ANTHROPIC_BASE_URL": "https://model.invalid", "ANTHROPIC_AUTH_TOKEN": "fake-login"}
        login.write_text(json.dumps({"env": data}))
        login.chmod(0o600)
        binary = self.root / name
        executables = [binary]
        if name == "codex":
            executables.append(binary.with_name(host.CODEX_HOST))
        elif name == "dsh":
            executables = [binary / "runtime/bin/node"]
            entry = binary / "node_modules/@deepseek-ai/dsh/lib/bin.js"
            entry.parent.mkdir(parents=True)
            entry.write_text("offline fixture")
        for path in executables:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!" + sys.executable + "\n" + FAKE)
            path.chmod(0o755)
        if name == "dsh":
            # Simulate an installed shared bundle even when the runner uses umask 077.
            entry.chmod(0o644)
            for file in (entry, *executables):
                for parent in file.parents:
                    if parent == self.root:
                        break
                    parent.chmod(0o755)
        config = dict(
            binary=binary,
            python=sys.executable,
            credential_path=login,
            proxy="http://127.0.0.1:1234",
        )
        return native.NativeCLI(name, config=config, stage=stage, logs=logs, uid=self.uid)

    def bridge(self, a):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        path = a.stage / "io.sock"
        sock.bind(str(path))
        path.chmod(0o600)
        if not os.geteuid():
            os.chown(path, a.uid, a.uid)
        sock.listen(1)
        sock.settimeout(5)
        return sock

    def test_each_cli_discovers_only_console_and_cleans_up(self):
        for name in native.BINARIES:
            with self.subTest(name=name):
                a = self.fixture(name)
                with contextlib.closing(a):
                    a.prepare()
                    info = json.loads((a.logs / "adapter.json").read_bytes())
                    self.assertEqual(info["tool_preflight"], "passed")
                    self.assertFalse(info["auth_verified"])
                    self.assertNotIn("container", info)
                    bridge = self.bridge(a)
                    a.start(
                        prompt="fixture only", deadline_ns=client.now() + 60 * 10**9, budget_s=60
                    )
                    env = a.launch["env"]
                    login = Path(env["GETHERE_LOGIN"])
                    self.assertNotEqual(login, a.files["login"])
                    self.assertEqual(login.stat().st_mode & 0o777, 0o440)
                    self.assertNotIn("fake-login", json.dumps(env))
                    self.assertEqual(len({env["HOME"], env["TMPDIR"], str(a.stage)}), 3)
                    with bridge.accept()[0] as conn:
                        conn.settimeout(3)
                        with conn.makefile("rb") as stream:
                            self.assertEqual(json.loads(stream.readline()), {})
                        conn.sendall(b'{"content":[{"type":"text","text":"simulated"}]}\n')
                    self.assertEqual(a.proc.wait(timeout=6), 0)
                    a.reader.join(timeout=2)
                    self.assertEqual(a.poll(), 0)
                    events = a.events()
                    self.assertTrue(a.tools_ready, events)
                    self.assertFalse(any(x["kind"].endswith("error") for x in events))
                    for directory in (a.stage, a.logs):
                        for path in directory.rglob("*"):
                            if path.is_file():
                                self.assertNotIn(b"fake-login", path.read_bytes())
                a.close()
                self.assertTrue(a.files["login"].is_file())
                for path in (login, Path(env["HOME"]), Path(env["TMPDIR"]), a.stage / "codex"):
                    self.assertFalse(path.exists())

    def test_exclusive_socket_and_exception_cleanup(self):
        a = self.fixture("agy")
        with contextlib.closing(a):
            a.prepare()
            self.bridge(a)
            path = a.stage / "io.sock"
            path.chmod(0o666)
            options = dict(prompt="fixture only", deadline_ns=client.now() + 10**10, budget_s=10)
            with self.assertRaises(PermissionError):
                a.start(**options)
            self.assertNotIn("env", a.launch)
            path.chmod(0o600)
            with (
                patch.object(subprocess, "Popen", side_effect=OSError("fixture")),
                self.assertRaises(OSError),
            ):
                a.start(**options)
            for key in ("GETHERE_LOGIN", "HOME", "TMPDIR"):
                self.assertFalse(Path(a.launch["env"][key]).exists())

    @unittest.skipUnless(sys.platform == "linux" and os.geteuid() == 0, "needs Linux root")
    def test_offline_uids_under_restrictive_umask(self):
        """Hold concurrent MCP calls and stop each process group independently."""
        # Docker Desktop can leave dormant tunnel devices in a --network none namespace.
        for _, name in socket.if_nameindex():
            flags = Path("/sys/class/net", name, "flags")
            if name != "lo" and (not flags.is_file() or int(flags.read_text(), 16) & 1):
                self.skipTest("requires an offline namespace with only loopback active")
        self.addCleanup(os.umask, os.umask(0o077))
        live = []
        with contextlib.ExitStack() as stack:
            for uid, name in enumerate(native.BINARIES, 63173):
                self.uid = uid
                a = stack.enter_context(contextlib.closing(self.fixture(name)))
                a.prepare()
                bridge = self.bridge(a)
                a.start(prompt="fixture only", deadline_ns=client.now() + 60 * 10**9, budget_s=60)
                conn = stack.enter_context(bridge.accept()[0])
                conn.settimeout(3)
                peer = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                pid, user, group = struct.unpack("3i", peer)
                self.assertEqual((user, group), (uid, uid))
                self.assertEqual(os.getpgid(pid), a.proc.pid)
                with conn.makefile("rb") as stream:
                    self.assertEqual(json.loads(stream.readline()), {})
                private = Path(a.launch["env"]["GETHERE_LOGIN"])
                self.assertEqual((private.stat().st_uid, private.stat().st_gid), (0, uid))
                self.assertEqual(a.stage.stat().st_mode & 0o777, 0o711)
                live.append((a, conn))

            self.assertEqual(len({a.launch["env"]["HOME"] for a, _ in live}), len(native.BINARIES))
            deadline = time.monotonic() + 3
            while not all(a.tools_ready for a, _ in live) and time.monotonic() < deadline:
                time.sleep(0.02)
            for a, conn in live:
                self.assertTrue(a.tools_ready, a.name)
                proc = a.proc
                self.assertIsNone(proc.poll())
                a.stop()
                a.close()
                self.assertIsNotNone(proc.poll())
                self.assertFalse(a.reader.is_alive())
                self.assertEqual(conn.recv(1), b"")
                for key in ("GETHERE_LOGIN", "HOME", "TMPDIR"):
                    self.assertFalse(Path(a.launch["env"][key]).exists())

            # A root-only installation must fail before the credential copy and clock start.
            dsh = next(a for a, _ in live if a.name == "dsh")
            (dsh.files["cli"] / "runtime").chmod(0o700)
            stage = self.stages / "denied"
            stage.mkdir()
            stage.chmod(0o711)
            denied = native.NativeCLI(
                "dsh", config=dsh.config, stage=stage, logs=dsh.logs, uid=dsh.uid
            )
            with (
                contextlib.closing(denied),
                self.assertRaisesRegex(PermissionError, "inaccessible"),
            ):
                denied.prepare()
            self.assertNotIn("env", denied.launch)

    def test_rejects_implicit_login_invalid_proxy_and_root_uid(self):
        with self.assertRaises(ValueError):
            native.preflight_cli("codex", {})
        a = self.fixture("agy")
        with self.assertRaises(ValueError):
            native.preflight_cli("agy", dict(a.config, proxy="https://name:password@proxy.invalid"))
        with self.assertRaises(ValueError):
            native.NativeCLI("agy", config=a.config, stage=a.stage, logs=a.logs, uid=0)
