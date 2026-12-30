# Agent adapters

The runner owns the clock, world, judge and checkpoints. By default each CLI runs in a
disposable Docker container and reaches the offline sandbox through one MCP tool,
`gethere.console`. The two workspaces are separate. The `smoke` fixture uses
no account or model.

## Operator settings

Pass a local JSON file with `python3 -m gethere --settings FILE …`. Keep it
outside the repository. Use absolute host paths and store only references
to credentials. Each adapter has independent settings.

```json
{
  "codex": {"home": "/srv/agents/codex", "binary": "/opt/codex/bin/codex"},
  "ds1214_cc": {"credential_path": "/srv/agents/ds-login.json", "binary": "/opt/bin/claude"},
  "qwen4_cc": {"credential_path": "/srv/agents/qwen-login.json", "binary": "/opt/bin/claude"},
  "agy": {"home": "/srv/agents/agy", "devbox": "gethere-cli"}
}
```

- `devbox` names a running Docker container (default `gethere-cli`). Its image
  supplies Linux, `/usr/bin/python3`, a shell and CLI dependencies. The new
  CLI container shares its network namespace. Use a trusted, dedicated devbox.
- `home` defaults to the runner's home directory. With sudo, set it explicitly.
  `credential_path` and `binary` override the defaults below. Set `model` to
  select a provider model ID for custom runs. [Primary v2](../../configs/primary_v2.json) pins all four IDs.
- Codex and agy accept an optional `proxy` HTTP(S) origin without credentials.
  GetHere sets no upstream proxy by default.
- The default model IDs leave reasoning effort to each CLI and provider.
  An explicit `model` may select an effort level. To continue an older agy
  run, use the exact model ID recorded in its checkpoint.

| Adapter | Default login relative to home | CLI location |
| --- | --- | --- |
| `codex` | `.codex/auth.json` | Native Linux binary from the devbox npm install, or a host binary alongside its matching `codex-code-mode-host` |
| `ds1214_cc` | `.config/gethere/ds1214_cc-login.json` | Standalone Claude Code binary at `.local/bin/claude` |
| `qwen4_cc` | `.config/gethere/qwen4_cc-login.json` | Same binary, separate model and credentials |
| `dsh` | `.config/gethere/dsh-login.json` | `.local/share/deepseek-harness/0.4.0-rc.1` under home, including `runtime/bin/node` and `node_modules` |
| `agy` | `.gemini/antigravity-cli/antigravity-oauth-token-unified` | `.local/share/antigravity-cli/bin/agy` under home |

On Docker, the runner mounts the selected login file read-only at
`/run/login`. Provide a dedicated file readable by the container user
(`1001:1001`). Keep unrelated secrets out of it. The CLI gets a temporary
`/home/agent`. Codex and agy link their login files there. The runner stages
the Codex executable pair and mounts other CLI executables or bundles read-only.

## Claude Code

The `ds1214_cc` and `qwen4_cc` profiles share one CLI adapter. Each runs in a
clean home with `--bare`, a single MCP console and a disposable session. Use
the same standalone Linux build for both. The adapter records its executable
digest. Each profile has a separate queue, checkpoint identity and token meter.

Configure an authorized Messages endpoint for each profile. The example below
shows the separate login file format, also used by the legacy `dsh` adapter.

```json
{"env": {"ANTHROPIC_BASE_URL": "https://provider.example", "ANTHROPIC_AUTH_TOKEN": "<provider token>"}}
```

The local relay sends a bearer token to `/v1/messages`, verifies HTTPS and
meters completed requests. Set `ca_path` to an absolute PEM bundle if needed
(`dsh_ca` remains supported). A local Claude Code test server may instead use
an explicit tokenless loopback origin such as `http://127.0.0.1:8080`. In Docker
this address belongs to the devbox network namespace.

Anthropic [does not support routing Claude Code to non-Claude models](https://code.claude.com/docs/en/gateways).
These are experimental compatibility profiles. Verify the exact served model
ID, streaming responses, tool calls and multi-image history with your provider.
The frozen Qwen profile sends the full `evokernel/qwen4-35b-a3b` ID, including
the prefix. Configure your endpoint to accept that exact ID for this study.
For example, five successive screenshots can place five images in the next
request. The relay keeps them all. A rejected request invalidates the trial.
Version 2.1.280 was exercised offline against a simulated Messages service.

## Legacy dsh

The dsh overlay keeps native planning, compaction, retries and model limits.
Check the provider's context and output limits before deploying a custom model.
If they differ from the CLI defaults, set `context_window` and
`max_output_tokens` (positive token counts) under `dsh`. Explicit overrides
appear in `adapter.json`. Request events record the actual `max_tokens` sent.

## Linux Native

The [single-slot backend](../../RUNTIME.md#linux-native) runs each configured CLI
under a private Linux UID. Set `credential_path` or `home` explicitly. The
operator copies only the selected login into a temporary read-only file in
`/dev/shm`. The CLI gets a separate temporary home. No devbox is used.

The default `binary` paths are `/usr/local/bin/codex` (with its matching
`codex-code-mode-host` alongside), `/usr/local/bin/claude`, `/opt/dsh` and `/usr/local/bin/agy`.
The default `python` is `/opt/venv/bin/python3`. Install these programs
and their dependencies in directories accessible to the CLI UID. Keep the
original login private. The proxy and model settings above still apply.

## Checks and traces

Run `python3 -B -m unittest tests.test_adapters` from the benchmark directory
for offline tests. The runner's `check` command checks local prerequisites.
Authentication and model availability require a live request. Before play,
Codex also probes the staged pair and MCP discovery offline without a login.

The adapters report readiness after MCP tool discovery. Token accounting uses
Codex completion events, complete Messages responses and agy step usage when
available. See [usage.py](../usage.py) for coverage. CLI retries can be hidden.
All built-in systems support fresh continuations with a restored world and workspace.
Native CLI session state is discarded.

## Adding an adapter

Use `--plugin MODULE` to load trusted code that calls
[`register_adapter(name, factory, preflight)`](./__init__.py).
The factory receives `config`, `stage` and `logs` as keyword arguments and
returns an `Adapter`. Pass the task prompt unchanged, expose only the console,
and timestamp events in host `CLOCK_MONOTONIC_RAW` nanoseconds. Implement
`prepare`, `start`, `poll`, `events`, `stop` and `close`. A continuation gets
a new adapter after the runtime restores the world and workspace. Plugins
previously inheriting `FreshOnly` can remove that import and base class.

Emit a `usage` event per completed inference with a unique nonnegative
`request_id`. Input includes cached tokens and output includes reasoning.
Optional `request` events with matching IDs expose missing responses.
A final `usage_summary` with the same counters is a cross-check.

```json
{"kind":"usage","request_id":7,"usage":{"input_tokens":100,"output_tokens":25}}
```
