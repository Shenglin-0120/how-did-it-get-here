"""Isolated DSH 0.4.0-rc.1 headless overlay. One stdio MCP, one loopback route."""

import json
from pathlib import Path
from urllib.parse import urlsplit

_NO = """
fs-sandbox working-directory session-environment
tool-plugin-manager plugin-manager session-log-deepseek session-title-llm
plugin-package-inventory-deepseek llm-pi-ai working-directory-context
otel session-telemetry-otel cli-account shell-env
tool-bash tool-pwsh tool-jobs tool-fs tool-fs-search agent-instructions
skill skill-filesystem tool-skill upstream-skills command-feedback
goal goal-round-driver command-goal plan-mode subagent agent-team
tool-agent-team subagent-spawn-in-process subagent-fork-in-process
tool-subagent-control tool-subagent tool-subagent-fork ptc-runtime
tool-todo tool-goal repeat-tool-reminder web web-search-deepseek
web-deepseek-api web-fetch-http tool-web mcp-resources tool-registry-ptc
llm-deepseek-account
""".split()


def make_config(profile_root, model, base_url, mcp_script, context_window=131072, *, ready_marker=None):
    root = Path(profile_root).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = root / "gethere.patch.json"
    url = urlsplit(base_url)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise ValueError("Only the host loopback adapter is permitted")
    if not Path(mcp_script).is_absolute():
        raise ValueError("MCP entrypoint must be absolute")
    args = ["-I", "-B", "-u", str(mcp_script)]
    if ready_marker is not None:
        args.append(str(ready_marker))
    rows = [{"id": key, "disabled": True} for key in _NO]
    rows += [
        {"id": "agent-default-model", "config": {"provider": "deepseek-official", "model": model}},
        {
            "id": "system-prompt",
            "config": {
                "includeRuntimeContext": False,
                "includeHarnessIdentity": False,
                "personaPrefix": "",
                "personaSuffix": "",
            },
        },
        {"id": "compaction-basic", "config": {"maxTokens": 8192, "minSummaryTokens": 2048}},
        {"id": "agent-loop", "config": {"maxParallelToolCalls": 1}},
        {"id": "tool-registry-native", "config": {"allow": ["mcp__gethere__console"]}},
        {
            "id": "llm-deepseek",
            "config": {
                "baseURL": base_url.rstrip("/"),
                "apiKeyEnv": "DEEPSEEK_API_KEY",
                "retryPolicy": {
                    "mode": "normal",
                    "maxRetries": 2,
                    "retryableCodes": [
                        "EMPTY_RESPONSE",
                        "RATE_LIMIT",
                        "SERVER",
                        "TIMEOUT",
                        "TRANSPORT",
                        "STREAM_CLOSED",
                    ],
                    "backoff": {"initialDelayMs": 1000, "maxDelayMs": 3000, "jitterRatio": 0.2},
                },
                "filesApiTimeoutMs": 1500,
                "fileUploadMaxRetries": 0,
                "maxTokens": 8192,
                "models": [
                    {
                        "id": model,
                        "name": model,
                        "inputModalities": ["text", "image"],
                        "contextWindow": context_window,
                        "maxTokens": 8192,
                        "imagePixelBudget": 921600,
                    }
                ],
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
                        "command": "/usr/bin/python3",
                        "args": args,
                        "toolLoading": "eager",
                        "toolCallTimeoutMs": 110000,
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
