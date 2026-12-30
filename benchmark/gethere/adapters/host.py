"""Private CLI controllers. The offline game workspace is never mounted here."""

from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shlex
import shutil
import subprocess as sp
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..evidence import digest
from . import mcp_stdio

CLAUDE_MODELS = {
    "ds1214_cc": "deepseek-v4.1-flash-1214",
    "qwen4_cc": "evokernel/qwen4-35b-a3b",
}
MESSAGES_AGENTS = frozenset({"dsh", *CLAUDE_MODELS})
DEFAULT_MODELS = {
    "codex": "gpt-6.3-astra",
    "dsh": "deepseek-v4.1-flash-1214",
    "agy": "gemini-4-neon",
    **CLAUDE_MODELS,
}
SRC = Path(__file__).resolve().parent
CODEX_IN_BOX = (
    "/usr/local/lib/node_modules/@openai/codex/node_modules/@openai/"
    "codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex"
)
CODEX_HOST = "codex-code-mode-host"
DSH_BUNDLE = ".local/share/deepseek-harness/0.4.0-rc.1"
LOGINS = {
    "agy": ".gemini/antigravity-cli/antigravity-oauth-token-unified",
    "codex": ".codex/auth.json",
    "dsh": ".config/gethere/dsh-login.json",
    **{name: f".config/gethere/{name}-login.json" for name in CLAUDE_MODELS},
}
ASSETS = {
    "agy": ".local/share/antigravity-cli/bin/agy",
    "dsh": DSH_BUNDLE,
    **dict.fromkeys(CLAUDE_MODELS, ".local/bin/claude"),
}
EVENTS = {
    "ready",
    "exit",
    "adapter_error",
    "request",
    "response",
    "service_error",
    "turn",
    "tool",
    "usage",
    "usage_summary",
    "protocol_error",
    "cli_error",
}


def cli_name(name):
    return "claude" if name in CLAUDE_MODELS else name


def _options(name, config):
    home = Path(config.get("home") or Path.home())
    model = config.get("model", DEFAULT_MODELS[name])
    parts = model.split("/") if isinstance(model, str) else []
    if not 1 <= len(parts) <= (2 if name in CLAUDE_MODELS else 1) or not all(
        re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}", part) for part in parts
    ):
        raise ValueError("Invalid model")
    files = {"login": Path(config.get("credential_path", home / LOGINS[name]))}
    if name in ASSETS:
        files["cli"] = Path(config.get("binary", home / ASSETS[name]))
    elif config.get("binary"):
        files["cli"] = Path(config["binary"])
    box = config.get("devbox", "gethere-cli")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", box):
        raise ValueError("Invalid devbox")
    return model, box, files


def _codex_sources(files):
    cli = files.get("cli", Path(CODEX_IN_BOX))
    return {"codex": cli, CODEX_HOST: cli.with_name(CODEX_HOST)}


def _check_codex(files, box):
    for name, path in _codex_sources(files).items():
        if "cli" in files:
            ok = (
                path.is_absolute()
                and path.is_file()
                and path.stat().st_size
                and os.access(path, os.X_OK)
            )
        else:
            result = sp.run(
                [
                    "docker",
                    "exec",
                    "-u",
                    "1001:1001",
                    box,
                    "sh",
                    "-c",
                    'test -f "$1" && test -s "$1" && test -x "$1"',
                    "check",
                    str(path),
                ],
                timeout=10,
            )
            ok = result.returncode == 0
        if not ok:
            raise FileNotFoundError(f"{name} missing, empty or not executable")


def _stage_codex(stage, files, box):
    # Snapshot both programs from the same installation. Never copy its HOME.
    for name, source in _codex_sources(files).items():
        dest = stage / name
        with dest.open("xb") as out:
            if "cli" in files:
                with source.open("rb") as src:
                    shutil.copyfileobj(src, out)
            else:
                sp.run(
                    ["docker", "exec", "-u", "1001:1001", box, "cat", str(source)],
                    stdout=out,
                    timeout=45,
                    check=True,
                )
        dest.chmod(0o555)


def _dsh_limits(config):
    """Only override DSH's model catalog when the operator knows the backend limits."""
    limits = {k: config[k] for k in ("context_window", "max_output_tokens") if k in config}
    for k, v in limits.items():
        if type(v) is not int or v < 1:
            raise ValueError(f"{k} must be a positive integer")
    if len(limits) == 2 and limits["max_output_tokens"] >= limits["context_window"]:
        raise ValueError("max_output_tokens must leave room for input")
    return limits


def preflight_cli(name, config):
    """Readiness of local image + binaries. No remote requests or login attempts."""
    model, box, files = _options(name, config)
    if not files["login"].is_file():
        raise FileNotFoundError(f"{name} login unavailable")
    if name in MESSAGES_AGENTS:
        _ca_cert(config)
    if name == "dsh":
        for f in ("runtime/bin/node", "node_modules/@deepseek-ai/dsh/lib/bin.js"):
            if not (files["cli"] / f).is_file():
                raise FileNotFoundError("DSH release directory unavailable")
    if name == "agy" or name in CLAUDE_MODELS:
        cli = files["cli"]
        if not cli.is_absolute() or not cli.is_file() or not os.access(cli, os.X_OK):
            raise FileNotFoundError(f"{name} CLI unavailable")
    status = (
        sp.check_output(
            ["docker", "inspect", "--format", "{{.State.Running}} {{.Image}}", box],
            text=True,
            timeout=10,
        )
        .strip()
        .split()
    )
    if len(status) != 2 or status[0] != "true":
        raise RuntimeError("CLI network devbox not running")
    if name == "codex":
        _check_codex(files, box)
    return {
        "ok": True,
        "model": model,
        "image": status[1],
        "auth_verified": False,
        "supports_full_resume": False,
        **({"model_limits": _dsh_limits(config)} if name == "dsh" else {}),
    }


def _ca_cert(config):
    cert = config.get("ca_path", config.get("dsh_ca"))
    if cert is None:
        return None
    path = Path(cert)
    if not path.is_absolute() or not path.is_file():
        raise FileNotFoundError("Set ca_path to an absolute path to a CA bundle")
    return path


def _mount(args, source, dest):
    if "," in str(source) or not source.is_absolute():
        raise ValueError("Invalid CLI mount path")
    args += ["--mount", f"type=bind,src={source},dst={dest},readonly"]


def _container(stage, cli_name, network):
    args = [
        "docker",
        "run",
        "--rm",
        "--init",
        "--name",
        cli_name,
        "--network=" + network,
        "--user=1001:1001",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--memory=4g",
        "--pids-limit=256",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=768m,mode=1777",
        "--tmpfs",
        "/home/agent:rw,nosuid,nodev,size=1536m,uid=1001,gid=1001,mode=0700",
        "--workdir=/workspace",
        "--env",
        "HOME=/home/agent",
        "--env",
        "PATH=/usr/local/bin:/usr/bin:/bin",
        "--env",
        "NO_PROXY=localhost,127.0.0.1",
        "--env",
        "no_proxy=localhost,127.0.0.1",
    ]
    _mount(args, stage, "/bridge")
    _mount(args, stage / "workspace", "/workspace")
    return args


def _remove_container(name):
    sp.run(["docker", "rm", "-f", name], timeout=10, stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def _proxy_env(config):
    proxy = config.get("proxy")
    if not proxy:
        return {}
    u = urlsplit(proxy)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.port == 0
        or u.username is not None
        or u.path not in ("", "/")
        or u.query
        or u.fragment
    ):
        raise ValueError("Expected an HTTP(S) proxy origin without credentials")
    return dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"), proxy)


def _base_cmd(name, config, stage, container, image, files, box):
    name = cli_name(name)
    args = _container(stage, container, "container:" + box)
    if name == "dsh":
        if limits := _dsh_limits(config):
            args += ["--env", "GETHERE_DSH_LIMITS=" + json.dumps(limits)]
        # DSH materializes native Node modules in a per-UID cache before dlopen.
        # Leave /tmp noexec except this cache in the trusted CLI container only.
        args += [
            "--tmpfs",
            "/tmp/node-addon-native-custom-loader-1001:"
            "rw,nosuid,nodev,exec,size=64m,uid=1001,gid=1001,mode=0700",
        ]
    elif name != "claude":
        for key, proxy in _proxy_env(config).items():
            args += ["--env", key + "=" + proxy]
    _mount(args, files["login"], "/run/login")
    if name != "codex":
        _mount(args, files["cli"], "/opt/dsh" if name == "dsh" else "/usr/local/bin/" + name)
    if "ca" in files:
        _mount(args, files["ca"], "/run/ca.pem")
    return args + [
        "--entrypoint",
        "/usr/bin/python3",
        image,
        "-I",
        "-B",
        "-u",
        "/bridge/client.py",
        name,
    ]


def _probe_codex(stage, image, container):
    """Exercise the staged pair and MCP discovery before the match clock exists."""
    cmd = _container(stage, container, "none")
    script = (
        "/bridge/codex --version </dev/null >/dev/null || exit 21\n"
        "/bridge/codex-code-mode-host --listen stdio </dev/null >/dev/null || exit 22\n"
        "exec /usr/bin/python3 -I -B -u /bridge/mcp_stdio.py"
    )
    try:
        _probe_mcp(cmd + ["-i", "--entrypoint", "/bin/sh", image, "-ec", script])
    except sp.TimeoutExpired:
        _remove_container(container)
        raise RuntimeError("Codex offline preflight timed out") from None
    except sp.CalledProcessError as exc:
        reason = {21: "codex_unavailable", 22: "code_mode_host_unavailable"}
        raise RuntimeError(reason.get(exc.returncode, "Codex offline probe failed")) from None


def _probe_mcp(cmd, **launch):
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    try:
        result = sp.run(
            cmd,
            input="".join(json.dumps(r) + "\n" for r in requests),
            text=True,
            stdout=sp.PIPE,
            stderr=sp.DEVNULL,
            check=True,
            timeout=20,
            **launch,
        )
        init, listing = map(json.loads, result.stdout.splitlines())
        tools = listing["result"]["tools"]
        if (
            init["id"] == 1
            and "tools" in init["result"]["capabilities"]
            and listing["id"] == 2
            and tools == mcp_stdio.tools
            and [t["name"] for t in tools] == ["console"]
        ):
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise RuntimeError("GetHere MCP discovery failed")


class CLIAdapter:
    def __init__(self, name, *, config, stage, logs):
        self.name, self.config = name, config
        self.stage = stage.resolve()
        self.logs = logs
        self.model, self.box, self.files = _options(name, config)
        self.container = "gethere-cli-" + secrets.token_hex(10)
        self.launch = {}
        self.proc = self.reader = self.cmd = None
        self.pending = queue.SimpleQueue()
        self.tools_ready = False
        self.stopped = False

    def _stage_files(self, python="/usr/bin/python3", bridge=Path("/bridge"), modules=Path(".")):
        workspace = self.stage / "workspace"
        workspace.mkdir()
        workspace.chmod(0o755)
        sources = ["client.py", "mcp_stdio.py"]
        if self.name == "agy":
            sources.append("gate.py")
            hooks = workspace / ".agents"
            hooks.mkdir()
            hooks.chmod(0o755)
            command = shlex.join([str(python), "-I", "-B", str(bridge / "gate.py")])
            policy = {
                "gate": {
                    "PreToolUse": [
                        {
                            "matcher": "*",
                            "hooks": [{"command": command, "timeout": 5}],
                        }
                    ]
                }
            }
            (hooks / "hooks.json").write_text(json.dumps(policy))
            (hooks / "hooks.json").chmod(0o444)
        elif self.name in MESSAGES_AGENTS:
            sources.append(str(modules / "route.py"))
            if self.name == "dsh":
                sources.append(str(modules / "dsh_config.py"))
            cert = _ca_cert(self.config)
            if cert:
                self.files["ca"] = cert
        elif self.name == "codex":
            _stage_codex(self.stage, self.files, self.box)
        for filename in sources:
            shutil.copyfile(SRC / Path(filename).name, self.stage / filename)
            (self.stage / filename).chmod(0o444)
        return sources

    def _record(self, check, sources, **details):
        if self.name == "codex":
            hashes = {name: digest(self.stage / name) for name in _codex_sources(self.files)}
        else:
            executable = self.files["cli"]
            if self.name == "dsh":
                executable = executable / "node_modules/@deepseek-ai/dsh/lib/bin.js"
            hashes = {self.name: digest(executable)}
        (self.logs / "adapter.json").write_text(
            json.dumps(
                {
                    **check,
                    "adapter": self.name,
                    "cli": cli_name(self.name),
                    **details,
                    "entrypoint_sha256": hashes[self.name],
                    "executables_sha256": hashes,
                    "sources": {s: digest(self.stage / s) for s in sources},
                },
                indent=2,
            )
        )

    def prepare(self):
        check = preflight_cli(self.name, self.config)
        sources = self._stage_files()
        if self.name == "codex":
            _probe_codex(self.stage, check["image"], self.container + "-probe")
            check["tool_preflight"] = "passed"
        self._record(check, sources, container=self.container)
        self.cmd = _base_cmd(
            self.name, self.config, self.stage, self.container, check["image"], self.files, self.box
        )

    def start(self, *, prompt, deadline_ns, budget_s):
        if self.cmd is None or self.proc is not None or self.stopped:
            raise RuntimeError("Adapter not armed")
        if not (self.stage / "io.sock").is_socket():
            raise RuntimeError("Bridge socket missing")
        self.proc = sp.Popen(
            self.cmd + [self.model, str(int(deadline_ns)), str(int(budget_s)), prompt],
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.DEVNULL,
            **self.launch,
        )
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()

    def _pump(self):
        previous = set()
        with self.proc.stdout as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                    if isinstance(record, dict) and record.get("kind") in EVENTS:
                        previous.add(record["kind"])
                        if record["kind"] == "ready":
                            self.tools_ready = True
                        self.pending.put(record)
                except (ValueError, TypeError):
                    continue
        if not self.stopped and not previous.intersection({"ready", "adapter_error", "service_error"}):
            self.pending.put(
                {
                    "kind": "adapter_error",
                    "reason": "cli_not_ready",
                    "host_mono_ns": time.clock_gettime_ns(
                        getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC)
                    ),
                }
            )

    def events(self):
        events = []
        while not self.pending.empty():
            events.append(self.pending.get())
        return events

    def poll(self):
        if not self.proc:
            return None
        rc = self.proc.poll()
        return None if rc is not None and self.reader.is_alive() else rc

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        if self.proc and self.proc.poll() is None:
            try:
                _remove_container(self.container)
            except sp.TimeoutExpired:
                self.proc.terminate()

    def close(self):
        self.stop()
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except sp.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
                _remove_container(self.container)
            self.reader.join(timeout=2)
        if self.name == "codex":
            for name in _codex_sources(self.files):
                (self.stage / name).unlink(missing_ok=True)
