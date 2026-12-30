"""Trusted, single-use CLI entry point inside a disposable front-end container.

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MCP = ROOT / "mcp_stdio.py"
MCP_READY = Path("/tmp/gethere-mcp-ready")
LOCK = threading.Lock()
COUNTERS = {
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "thinking_tokens",
    "cache_read_tokens",
    "total_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "inputTokens",
    "outputTokens",
    "cacheReadTokens",
    "totalTokens",
}


def now():
    return time.clock_gettime_ns(getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC))


def emit(kind, **fields):
    with LOCK:
        print(json.dumps(dict(kind=kind, host_mono_ns=now(), **fields)), flush=True)


def usage(obj):
    if not isinstance(obj, dict):
        return {}
    return {k: v for k, v in obj.items() if k in COUNTERS and type(v) is int and v >= 0}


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


def failure(message):
    """Classify explicit transport errors, never classify a slow valid response."""
    if re.search(
        r"(?i)\b(?:429|RESOURCE_EXHAUSTED|RATE_LIMIT)\b|too many requests|rate limit|quota exceeded|usage limit",
        message,
    ):
        return "rate_limit"
    if re.search(
        r"(?i)\b(?:401|403|unauthenticated|unauthorized)\b|authentication failed|login required",
        message,
    ):
        return "authentication"
    if re.search(
        r"(?i)(?:\bHTTP|status(?: code)?|upstream)[ :]+5\d\d\b|server error|overloaded|service unavailable",
        message,
    ):
        return "upstream"
    if re.search(
        r"(?i)stream idle timeout|timeout waiting for (?:the )?stream|request timed out|deadline exceeded|timed out waiting for response",
        message,
    ):
        return "timeout"
    if re.search(
        r"(?i)tls:|SSLError|stream (?:disconnected|closed|ended|interrupted)|broken pipe|unexpected EOF|connection (?:refused|reset)|network error|error sending request|^reconnecting\.{0,3} \d+/\d+",
        message,
    ):
        return "transport"
    return None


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


def report_cli_error(name, error, fallback="cli"):
    message = str(error.get("error") or error.get("message") or "")
    if name == "codex" and (reason := codex_tool_failure(message)):
        emit("adapter_error", reason=reason, source="cli")
    elif reason := failure(message):
        emit("service_error", reason=reason, source="cli")
    else:
        emit("cli_error", reason=fallback, source="cli")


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
    if not isinstance(record, dict):
        return
    action = record.get("type") or record.get("event")
    if not isinstance(action, str):
        return
    if name == "dsh" and action in ("tool_call", "tool_result"):
        emit("tool", state="start" if action == "tool_call" else "end")
        return
    if action in ("turn.failed", "error") or record.get("error") or record.get("is_error"):
        report_cli_error(name, record)
        return
    if name == "codex":
        if action == "turn.started":
            emit("turn", state="start")
        if action == "turn.completed":
            emit("turn", state="end", usage=usage(record.get("usage")))
        if action in ("item.started", "item.completed"):
            item = record.get("item")
            if not isinstance(item, dict):
                return
            typ = item.get("type")
            if typ == "error":
                report_cli_error(name, item, "codex_item_error")
            elif typ in ("command_execution", "file_change", "web_search", "collab_tool_call"):
                emit("protocol_error", reason="unexpected_native_tool")
            elif typ == "mcp_tool_call":
                if item.get("server") != "gethere" or item.get("tool") != "console":
                    emit("protocol_error", reason="unexpected_mcp_tool")
                else:
                    emit("tool", state="start" if action == "item.started" else "end")
    elif name == "agy":
        payload = record.get(action)
        obj = payload if isinstance(payload, dict) else record
        if obj.get("error"):
            kind = failure(str(obj["error"]))
            emit("service_error" if kind else "cli_error", reason=kind or "cli", source="cli")
        if action in ("init", "step_update", "done", "result"):
            meta = {"usage": usage(obj.get("usage"))}
            for key in ("step_index", "duration_seconds", "index", "num_turns"):
                if isinstance(obj.get(key), (int, float)):
                    meta[key] = obj[key]
            emit("turn", state=action, **meta)
    elif name == "dsh":
        reason = record.get("reason")
        if action in ("session", "final"):
            fields = {}
            if action == "final" and isinstance(reason, dict):
                kind = reason.get("kind")
                if kind in ("completed", "error", "aborted", "max-tokens"):
                    fields["stop_reason"] = kind
            emit("turn", state=action, **fields)
        if action == "final" and isinstance(reason, dict) and reason.get("error"):
            kind = failure(str(reason.get("error")))
            emit("service_error" if kind else "cli_error", reason=kind or "cli", source="cli")


def codex_command(model, prompt, budget, deadline):
    args = ["-I", "-B", "-u", str(MCP), str(MCP_READY), str(deadline)]
    cfg = (
        f"mcp_servers.gethere={{command={json.dumps(sys.executable, ensure_ascii=False)},"
        f"args={json.dumps(args, ensure_ascii=False, separators=(',', ':'))},"
        'required=true,default_tools_approval_mode="approve",startup_timeout_sec=12,'
        f"tool_timeout_sec={budget}}}"
    )
    cmd = [
        str(ROOT / "codex"),
        "--no-daemon",
        "-a",
        "never",
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--color",
        "never",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--json",
        "--model",
        model,
        "-c",
        'web_search="disabled"',
        "-c",
        "otel.log_user_prompt=false",
        "-c",
        cfg,
    ]
    for flag in (
        "shell_tool",
        "unified_exec",
        "view_image",
        "multi_agent",
        "apps",
        "image_generation",
        "memories",
        "shell_snapshot",
    ):
        cmd.extend(["--disable", flag])
    return cmd + [prompt]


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


def main(name, model, deadline, budget, prompt):
    os.umask(0o077)
    deadline, budget = int(deadline), int(budget)
    if now() >= deadline:
        return 124
    home = Path.home()
    done = threading.Event()
    route = None
    watchers = []

    def watch(target, path):
        thread = threading.Thread(target=target, args=(path, done), daemon=True)
        thread.start()
        watchers.append(thread)

    env = os.environ.copy()
    if name == "agy":
        cli = home / ".gemini/antigravity-cli"
        cfg = home / ".gemini/config"
        cli.mkdir(parents=True)
        cfg.mkdir()
        (cfg / ".migrated").touch()
        (cli / "antigravity-oauth-token-unified").symlink_to("/run/login")
        (cli / "antigravity-oauth-token-unified-session").touch()
        MCP_config = {
            "mcpServers": {
                "gethere": {
                    "command": sys.executable,
                    "args": ["-I", "-B", "-u", str(MCP), str(MCP_READY), str(deadline)],
                    "enabledTools": ["console"],
                    "timeoutSeconds": budget,
                }
            }
        }
        (cfg / "mcp_config.json").write_text(json.dumps(MCP_config))
        cmd = agy_command(model, prompt, budget)
        watch(watch_agy, cli / "cli.log")
    elif name == "codex":
        cfg = home / ".codex"
        cfg.mkdir()
        (cfg / "auth.json").symlink_to("/run/login")
        env["CODEX_HOME"] = str(cfg)
        env["RUST_LOG"] = "error,codex_otel.trace_safe=info"
        cmd = codex_command(model, prompt, budget, deadline)
    elif name == "dsh":
        sys.path.insert(0, str(ROOT))
        from dsh_config import make_config
        from route import open_route

        route = open_route(deadline, model, emit)
        url = f"http://127.0.0.1:{route.server_port}"
        profile = home / ".dsh"
        overlay = make_config(
            profile,
            model,
            url,
            MCP,
            ready_marker=MCP_READY,
            budget_s=budget,
            deadline_ns=deadline,
            **json.loads(env.pop("GETHERE_DSH_LIMITS", "{}")),
        )
        env.update(
            DSH_HOME=str(profile),
            DEEPSEEK_API_KEY=route.ticket,
            DEEPSEEK_BASE_URL=url,
            DSH_TELEMETRY_DISABLED="1",
            TERM="dumb",
            LANG="C.UTF-8",
            USER="agent",
        )
        env["PATH"] = "/opt/dsh/runtime/bin:" + env["PATH"]
        cmd = [
            "/opt/dsh/runtime/bin/node",
            "/opt/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js",
            "--profile",
            "headless",
            "--patch",
            str(overlay),
            "--json",
            prompt,
        ]
    else:
        raise ValueError("Unsupported client")
    try:
        stderr = sp.PIPE if name == "codex" else sp.STDOUT
        with sp.Popen(cmd, env=env, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=stderr) as child:
            if name == "codex":
                diagnostics = threading.Thread(
                    target=codex_diagnostics, args=(child.stderr,), daemon=True
                )
                diagnostics.start()
            watch(watch_mcp, MCP_READY)
            for raw in child.stdout:
                cli_line(name, raw)
            rc = child.wait()
            if name == "codex":
                diagnostics.join()
    finally:
        done.set()
        for watcher in watchers:
            watcher.join(1)
        if route:
            route.done.set()
            route.shutdown()
            route.server_close()
    emit("exit", rc=rc)
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:]))
    except Exception as exc:
        emit("adapter_error", reason=type(exc).__name__)
        sys.exit(70)
