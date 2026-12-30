# Optional research tools

Run these scripts from `benchmark/`. The standard evaluation runs independently of this directory.

- `python3 research/human_baselines.py --out PATH` fetches external leaderboards and saves timing summaries and caveats. Use `--help` to inspect options offline.
- `python3 research/llm_proxy_d.py --help` lists latency and telemetry options. The delay applies before forwarding a request. The throttle paces SSE data events, which can contain multiple model tokens.
- `scripts/preflight_concurrency.py --test-llm-proxy` still supports `--inject-ttft-ms` and `--throttle-tps`. This optional Docker preflight starts a game and uses a local simulated upstream with disposable credentials.

For an experimental model loop inside the sandbox, start the proxy separately with `--upstream`, `--unix-sock` and `--telemetry-log`. Pass the same socket path to `python3 -m gethere.orchestrator start --proxy-socket PATH` alongside the usual world arguments. Keep the socket in a private directory. The caller owns the proxy lifetime and passes any `--key-file` or `--ca-cert` directly to the proxy.
