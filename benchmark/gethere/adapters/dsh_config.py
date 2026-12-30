"""Isolated DSH 0.4.0-rc.1 headless overlay. One stdio MCP, one loopback route."""

import json
from pathlib import Path
from urllib.parse import urlsplit

# Planning stays inside the session. Only the console can affect the game.
TOOLS = ("mcp__gethere__console", "todo_write", "get_goal", "create_goal", "update_goal")

_NO = """
fs-sandbox working-directory session-environment
tool-plugin-manager plugin-manager session-log-deepseek session-title-llm
plugin-package-inventory-deepseek llm-pi-ai working-directory-context
otel session-telemetry-otel cli-account shell-env
tool-bash tool-pwsh tool-jobs tool-fs tool-fs-search agent-instructions
skill skill-filesystem tool-skill upstream-skills
subagent agent-team
tool-agent-team subagent-spawn-in-process subagent-fork-in-process
tool-subagent-control tool-subagent tool-subagent-fork ptc-runtime
web web-search-deepseek
web-deepseek-api web-fetch-http tool-web mcp-resources tool-registry-ptc
llm-deepseek-account
""".split()


def make_config(
    profile_root,
    model,
    base_url,
    mcp_script,
    *,
    budget_s,
    deadline_ns,
    ready_marker,
    python="/usr/bin/python3",
    context_window=None,
    max_output_tokens=None,
):
    root = Path(profile_root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = root / "gethere.patch.json"
    url = urlsplit(base_url)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise ValueError("Only the host loopback adapter is permitted")
    if not Path(mcp_script).is_absolute():
        raise ValueError("MCP entrypoint must be absolute")
    args = ["-I", "-B", "-u", str(mcp_script), str(ready_marker), str(deadline_ns)]
    catalog = {"id": model, "name": model, "inputModalities": ["text", "image"]}
    if context_window is not None:
        catalog["contextWindow"] = context_window
    rows = [{"id": key, "disabled": True} for key in _NO]
    if max_output_tokens is not None:
        catalog["maxTokens"] = max_output_tokens
        # DSH 0.4 requests up to 65,536 tokens for summaries independently of the catalog.
        if max_output_tokens < 65536:
            rows.append({"id": "compaction-basic", "config": {"maxTokens": max_output_tokens}})
    rows += [
        {"id": "agent-default-model", "config": {"provider": "deepseek-official", "model": model}},
        {"id": "tool-registry-native", "config": {"allow": list(TOOLS)}},
        {
            "id": "llm-deepseek",
            "config": {
                "baseURL": base_url.rstrip("/"),
                "apiKeyEnv": "DEEPSEEK_API_KEY",
                "models": [catalog],
            },
        },
        {
            "insert": [
                {
                    "id": "mcp-gethere",
                    "name": "@deepseek-ai/dsh-mcp-client",
                    "config": {
                        "serverName": "gethere",
                        "transport": "stdio",
                        "command": python,
                        "args": args,
                        "toolLoading": "eager",
                        "toolCallTimeoutMs": budget_s * 1000,
                        "startupTimeoutMs": 12000,
                        "failOnStartupError": True,
                    },
                }
            ]
        },
    ]
    target.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    target.chmod(0o600)
    return target
