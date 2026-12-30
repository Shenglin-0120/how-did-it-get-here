"""Trusted, single-use CLI entry point with a disposable profile.

Only fixed event classes and numeric usage leave the container. Never forward
provider messages, generated text, shell output or authentication diagnostics.
"""

from __future__ import annotations

import json
import os
import re
import subprocess as sp
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MCP = ROOT / "mcp_stdio.py"
MCP_READY = Path(os.getenv("TMPDIR", "/tmp")) / "gethere-mcp-ready"
LOCK = threading.Lock()
COUNTERS = frozenset(
    "input_tokens cached_input_tokens cache_write_input_tokens output_tokens reasoning_output_tokens "
    "thinking_tokens cache_read_tokens total_tokens cache_creation_input_tokens cache_read_input_tokens "
    "inputTokens outputTokens cacheReadTokens totalTokens".split()
)


def now():
    return time.clock_gettime_ns(getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC))


def emit(kind, **fields):
    with LOCK:
        print(json.dumps(dict(kind=kind, host_mono_ns=now(), **fields)), flush=True)


def usage(obj):
    if not isinstance(obj, dict):
        return {}
    return {k: v for k, v in obj.items() if k in COUNTERS and type(v) is int and v >= 0}


# Match only explicit CLI diagnostics. Response text and tool output never enter this table.
ERROR_PATTERNS = {
    "rate_limit": r"\b(?:429|RESOURCE_EXHAUSTED|RATE_LIMIT)\b|too many requests|rate limit|quota exceeded|usage limit",
    "authentication": r"\b(?:401|403|unauthenticated|unauthorized)\b|authentication failed|login required",
    "configuration": r"(?:\bHTTP|status(?: code)?|upstream)[ :]+(?:400|404|422)\b",
    "upstream": r"(?:\bHTTP|status(?: code)?|upstream)[ :]+5\d\d\b|server error|overloaded|service unavailable",
    "timeout": (
        r"stream idle timeout|timeout waiting for (?:the )?stream|request timed out|"
        r"deadline exceeded|timed out waiting for response"
    ),
    "transport": (
        r"tls:|SSLError|stream (?:disconnected|closed|ended|interrupted)|broken pipe|unexpected EOF|"
        r"connection (?:refused|reset)|network error|error sending request|^reconnecting\.{0,3} \d+/\d+"
    ),
}


def failure(message):
    for reason, pattern in ERROR_PATTERNS.items():
        if re.search(pattern, message, re.I):
            return reason
    return None


def watch_mcp(path, done, timeout=20):
    """Observe live MCP discovery even while the CLI emits no output."""
    limit = time.monotonic() + timeout
    while not done.is_set() and not path.is_file():
        if time.monotonic() >= limit:
            emit("adapter_error", reason="gethere_mcp_unavailable", source="startup")
            return
        done.wait(0.05)
    if path.is_file():
        emit("ready")


def mcp_args(deadline):
    return ["-I", "-B", "-u", str(MCP), str(MCP_READY), str(deadline)]


def report_cli_error(error, *, codex=False, fallback="cli"):
    message = str(error.get("error") or error.get("message") or "")
    if codex and (reason := codex_tool_failure(message)):
        emit("adapter_error", reason=reason, source="cli")
    elif reason := failure(message):
        emit("service_error", reason=reason, source="cli")
    else:
        emit("cli_error", reason=fallback, source="cli")


def is_error(action, obj):
    return action in ("turn.failed", "error") or bool(obj.get("error") or obj.get("is_error"))


def codex_command(model, prompt, budget, deadline):
    cfg = (
        f"mcp_servers.gethere={{command={json.dumps(sys.executable, ensure_ascii=False)},"
        f"args={json.dumps(mcp_args(deadline), ensure_ascii=False, separators=(',', ':'))},"
        'required=true,default_tools_approval_mode="approve",startup_timeout_sec=12,'
        f"tool_timeout_sec={budget}}}"
    )
    cmd = [
        str(ROOT / "codex"),
        *"--no-daemon -a never exec --ignore-user-config --ephemeral --color never".split(),
        *"--skip-git-repo-check --sandbox read-only --json --model".split(),
        model,
        "-c",
        'web_search="disabled"',
        "-c",
        "otel.log_user_prompt=false",
        "-c",
        cfg,
    ]
    disabled = (
        "shell_tool unified_exec view_image multi_agent apps image_generation memories shell_snapshot"
    )
    for flag in disabled.split():
        cmd.extend(["--disable", flag])
    return cmd + [prompt]


# Codex 0.170 emits one numeric trace for each completed inference, including
# tool steps long before exec --json emits its single turn.completed summary.
CODEX_COMPLETED = re.compile(
    rb"^\d{4}-\d\d-\d\dT[\d:.]+Z\s+INFO codex_otel\.trace_safe: "
    rb'event\.name="codex\.sse_event" event\.kind=response\.completed '
)
CODEX_COUNTS = {
    b"input": "input_tokens",
    b"output": "output_tokens",
    b"cached": "cached_input_tokens",
    b"cache_write": "cache_write_input_tokens",
    b"reasoning": "reasoning_output_tokens",
}


def codex_diagnostics(stream):
    # Never relay raw diagnostics or mix them into the JSON protocol on stdout.
    index = 0
    for line in stream:
        if match := CODEX_COMPLETED.match(line):
            counts = {}
            for field in line[match.end() :].split(None, 6):
                key, _, value = field.partition(b"=")
                if not key.endswith(b"_token_count"):
                    break
                name = CODEX_COUNTS.get(key.removesuffix(b"_token_count"))
                if name and len(value) <= 18 and value.isdigit():
                    counts[name] = int(value)
            if any(counts.values()):  # WebSocket warm-up can report all zeros.
                index += 1
                emit("usage", source="response.completed", request_id=index, usage=counts)
        elif b"codex_otel." not in line:
            cli_line("codex", line)


def codex_tool_failure(message):
    """Recognize local startup errors before matching remote transport failures."""
    text = message.lower().replace("-", " ")
    if "code mode is unavailable" in text or (
        "code mode host" in text
        and re.search(
            r"failed to (?:spawn|start|launch)|not found|missing|permission denied|no such file", text
        )
    ):
        return "code_mode_host_unavailable"
    if (
        "mcp" in text
        and "gethere" in text
        and re.search(
            r"failed to (?:start|initialize|launch)|startup failed|initialization failed|"
            r"handshak(?:e|ing).*failed|timed out .*initializ",
            text,
        )
    ):
        return "gethere_mcp_unavailable"
    return None


def codex_event(action, record):
    if is_error(action, record):
        report_cli_error(record, codex=True)
    elif action == "turn.started":
        emit("turn", state="start")
    elif action == "turn.completed":
        emit("turn", state="end", usage=usage(record.get("usage")))
    elif action in ("item.started", "item.completed") and isinstance(item := record.get("item"), dict):
        typ = item.get("type")
        if typ == "error":
            report_cli_error(item, codex=True, fallback="codex_item_error")
        elif typ in ("command_execution", "file_change", "web_search", "collab_tool_call"):
            emit("protocol_error", reason="unexpected_native_tool")
        elif typ == "mcp_tool_call":
            if item.get("server") != "gethere" or item.get("tool") != "console":
                emit("protocol_error", reason="unexpected_mcp_tool")
            else:
                emit("tool", state="start" if action == "item.started" else "end")


def agy_command(model, prompt, budget):
    settings = {
        "permissions": {
            "allow": ["mcp(gethere/console)"],
            "deny": ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)"],
        }
    }
    return [
        "agy",
        "--no-server",
        "--disable-slash-commands",
        "--model",
        model,
        "--settings",
        json.dumps(settings),
        "--output-format",
        "stream-json",
        "--print-timeout",
        f"{budget}s",
        "-p",
        prompt,
    ]


def agy_trace(line):
    """Monitor only generation failures. Ignore auxiliary telemetry errors."""
    if not re.match(r"^[IWEF]\d{4} \d\d:\d\d:\d\d\.\d+", line):
        return
    if "play.googleapis.com/log" in line:
        return
    if "machine_generate.go:" not in line and "streamGenerateContent" not in line:
        return
    if "ResponseID:" in line:
        emit("response", source="generation_log")
    elif "failed" in line or "error" in line.lower() or "retrying" in line:
        emit("service_error", reason=failure(line) or "generation", source="generation_log")


def watch_agy(path, done):
    # The CLI can silently recover after a failed request; native JSON alone
    # does not expose those retries. Read only the per-container operational log.
    handle = None
    try:
        while True:
            final = done.wait(0.2)
            if path.is_file():
                st = path.stat()
                if (
                    handle is None
                    or st.st_ino != os.fstat(handle.fileno()).st_ino
                    or st.st_size < handle.tell()
                ):
                    if handle is not None:
                        handle.close()
                    handle = path.open("rb")
                for line in handle:
                    agy_trace(line.decode("utf-8", "replace"))
            if final:
                break
    except OSError:
        emit("cli_error", reason="diagnostic_log_unavailable")
    finally:
        if handle:
            handle.close()


def agy_event(action, record):
    if is_error(action, record):
        return report_cli_error(record)
    payload = record.get(action)
    obj = payload if isinstance(payload, dict) else record
    if obj.get("error"):
        report_cli_error(obj)
    if action in ("init", "step_update", "done", "result"):
        fields = ("step_index", "duration_seconds", "index", "num_turns")
        meta = {k: obj[k] for k in fields if type(obj.get(k)) in (int, float)}
        emit("turn", state=action, usage=usage(obj.get("usage")), **meta)


def dsh_event(action, record):
    # A tool error can contain arbitrary model output. Do not interpret it as a service error.
    if action in ("tool_call", "tool_result"):
        return emit("tool", state="start" if action == "tool_call" else "end")
    if is_error(action, record):
        return report_cli_error(record)
    if action in ("session", "final"):
        reason = record.get("reason") if action == "final" else None
        if not isinstance(reason, dict):
            return emit("turn", state=action)
        kind = reason.get("kind")
        allowed = ("completed", "error", "aborted", "max-tokens")
        emit("turn", state=action, **({"stop_reason": kind} if kind in allowed else {}))
        if reason.get("error"):
            report_cli_error(reason)


CONSOLE = "mcp__gethere__console"


def claude_command(binary, model, prompt, deadline):
    server = {"command": sys.executable, "args": mcp_args(deadline)}
    return [
        binary or "/usr/local/bin/claude",
        *"--bare --disable-slash-commands --no-session-persistence --strict-mcp-config".split(),
        "--mcp-config",
        json.dumps({"mcpServers": {"gethere": server}}),
        "--tools",
        "",  # Disable built-ins. --allowedTools alone only pre-approves a tool.
        "--allowedTools",
        CONSOLE,
        *"--permission-mode dontAsk --verbose --output-format stream-json --model".split(),
        model,
        "-p",
        prompt,
    ]


def claude_event(action, record):
    # The Messages route meters each inference. Assistant chunks and tool calls
    # may repeat its usage; only the final CLI aggregate is a separate check.
    subtype = record.get("subtype")
    if action == "result":
        emit("turn", state="end", usage=usage(record.get("usage")))
        if record.get("permission_denials"):
            return emit("adapter_error", reason="tool_permission_denied", source="cli")
        if type(status := record.get("api_error_status")) is int and 400 <= status < 600:
            return emit("service_error", reason=f"http_{status}", source="cli")
        if record.get("is_error") or subtype != "success":
            report_cli_error({"error": record.get("errors")}, fallback="claude_result_error")
    elif action == "system" and subtype == "init":
        tools = record.get("tools")
        if not isinstance(tools, list) or CONSOLE not in tools:
            return emit("adapter_error", reason="gethere_mcp_unavailable", source="startup")
        if tools != [CONSOLE]:
            return emit("protocol_error", reason="unexpected_native_tool")
        version = record.get("claude_code_version")
        fields = {"cli_version": version} if re.fullmatch(r"\d+\.\d+\.\d+", str(version)) else {}
        emit("turn", state="start", **fields)
    elif action == "system" and subtype == "api_retry":
        emit("service_error", reason="api_retry", source="cli")
    elif action == "rate_limit_event":
        if (record.get("rate_limit_info") or {}).get("status") == "rejected":
            emit("service_error", reason="rate_limit", source="cli")
    elif action == "error" or (action == "assistant" and record.get("error")):
        report_cli_error(record)
    elif action in ("assistant", "user"):
        for block in (record.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if action == "assistant" and block.get("type") == "tool_use":
                if block.get("name") != CONSOLE:
                    return emit("protocol_error", reason="unexpected_native_tool")
                emit("tool", state="start")
            elif action == "user" and block.get("type") == "tool_result":
                emit("tool", state="end")


EVENT_HANDLERS = {
    "codex": codex_event,
    "agy": agy_event,
    "dsh": dsh_event,
    "claude": claude_event,
}


def cli_line(name, raw):
    try:
        record = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        # Codex can send startup diagnostics and reconnect notices to stderr.
        if name == "codex":
            reason = codex_tool_failure(raw.decode(errors="replace"))
            if reason:
                emit("adapter_error", reason=reason, source="cli")
            elif re.match(rb"^Reconnecting\.{0,3} \d+/\d+", raw):
                emit("service_error", reason="transport", source="cli")
        return
    if isinstance(record, dict):
        action = record.get("type") or record.get("event")
        if isinstance(action, str):
            EVENT_HANDLERS[name](action, record)


def messages_route(env, login, model, deadline, cleanup, *, claude):
    sys.path.insert(0, env.pop("GETHERE_MODULES", str(ROOT)))
    from route import open_route

    ca = Path(env.pop("GETHERE_CA", "/run/ca.pem"))
    route = open_route(deadline, model, emit, login=login, ca=ca, claude=claude)
    cleanup.callback(route.server_close)
    cleanup.callback(route.shutdown)
    cleanup.callback(route.done.set)
    return f"http://127.0.0.1:{route.server_port}", route.ticket


def prepare(name, model, deadline, budget, prompt, cleanup):
    """Build the CLI invocation and tie every per-trial resource to the same scope."""
    home = Path.home()

    def watch(target, path):
        done = threading.Event()
        thread = threading.Thread(target=target, args=(path, done), daemon=True)
        thread.start()
        cleanup.callback(thread.join, 1)
        cleanup.callback(done.set)

    env = os.environ.copy()
    login = Path(env.pop("GETHERE_LOGIN", "/run/login"))
    binary = env.pop("GETHERE_CLI", None)
    if name == "agy":
        cli = home / ".gemini/antigravity-cli"
        cfg = home / ".gemini/config"
        cli.mkdir(parents=True)
        cfg.mkdir()
        (cfg / ".migrated").touch()
        (cli / "antigravity-oauth-token-unified").symlink_to(login)
        (cli / "antigravity-oauth-token-unified-session").touch()
        server = dict(
            command=sys.executable,
            args=mcp_args(deadline),
            enabledTools=["console"],
            timeoutSeconds=budget,
        )
        (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {"gethere": server}}))
        cmd = agy_command(model, prompt, budget)
        if binary:
            cmd[0] = binary
        watch(watch_agy, cli / "cli.log")
    elif name == "codex":
        cfg = home / ".codex"
        cfg.mkdir()
        (cfg / "auth.json").symlink_to(login)
        env["CODEX_HOME"] = str(cfg)
        env["RUST_LOG"] = "error,codex_otel.trace_safe=info"
        cmd = codex_command(model, prompt, budget, deadline)
    elif name == "claude":
        url, ticket = messages_route(env, login, model, deadline, cleanup, claude=True)
        # Ignore provider, user and proxy settings inherited from the devbox image.
        keep = ("HOME", "PATH", "TMPDIR", "LANG", "USER", "LOGNAME", "NO_PROXY", "no_proxy")
        env = {k: env[k] for k in keep if k in env}
        env.update(
            ANTHROPIC_API_KEY=ticket,
            ANTHROPIC_BASE_URL=url,
            ANTHROPIC_DEFAULT_HAIKU_MODEL=model,
            ANTHROPIC_DEFAULT_SONNET_MODEL=model,
            ANTHROPIC_DEFAULT_OPUS_MODEL=model,
            ANTHROPIC_DEFAULT_FABLE_MODEL=model,
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
            CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT="0",
            ENABLE_TOOL_SEARCH="false",
            MCP_TOOL_TIMEOUT=str(budget * 1000),
            API_TIMEOUT_MS=str(budget * 1000),
        )
        cmd = claude_command(binary, model, prompt, deadline)
    elif name == "dsh":
        url, ticket = messages_route(env, login, model, deadline, cleanup, claude=False)
        from dsh_config import make_config

        profile = home / ".dsh"
        overlay = make_config(
            profile,
            model,
            url,
            MCP,
            ready_marker=MCP_READY,
            python=sys.executable,
            budget_s=budget,
            deadline_ns=deadline,
            **json.loads(env.pop("GETHERE_DSH_LIMITS", "{}")),
        )
        env.update(
            DSH_HOME=str(profile),
            DEEPSEEK_API_KEY=ticket,
            DEEPSEEK_BASE_URL=url,
            DSH_TELEMETRY_DISABLED="1",
            TERM="dumb",
            LANG="C.UTF-8",
            USER="agent",
        )
        bundle = Path(binary or "/opt/dsh")
        env["PATH"] = str(bundle / "runtime/bin") + ":" + env["PATH"]
        cmd = [
            str(bundle / "runtime/bin/node"),
            str(bundle / "node_modules/@deepseek-ai/dsh/lib/bin.js"),
            "--profile",
            "headless",
            "--patch",
            str(overlay),
            "--json",
            prompt,
        ]
    else:
        raise ValueError("Unsupported client")
    watch(watch_mcp, MCP_READY)
    return cmd, env


def main(name, model, deadline, budget, prompt):
    os.umask(0o077)
    deadline, budget = int(deadline), int(budget)
    if now() >= deadline:
        return 124
    with ExitStack() as cleanup:
        cmd, env = prepare(name, model, deadline, budget, prompt, cleanup)
        stderr = sp.PIPE if name == "codex" else sp.STDOUT
        with sp.Popen(cmd, env=env, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=stderr) as child:
            if name == "codex":
                diagnostics = threading.Thread(
                    target=codex_diagnostics, args=(child.stderr,), daemon=True
                )
                diagnostics.start()
            for raw in child.stdout:
                cli_line(name, raw)
            rc = child.wait()
            if name == "codex":
                diagnostics.join()
    emit("exit", rc=rc)
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:]))
    except Exception as exc:
        emit("adapter_error", reason=type(exc).__name__)
        sys.exit(70)
