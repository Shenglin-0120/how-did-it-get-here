"""Loopback fixture for the optional proxy preflight. No account or external model needed."""

import json
import secrets
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .llm_proxy_d import ProxyConfig, UnixThreadingHTTPServer, make_handler


@contextmanager
def _serve(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def mock_proxy(run_dir: Path, inject_ttft_ms: float, throttle_tps: float):
    secret = secrets.token_hex(24)

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            ok = self.headers.get("Authorization") == f"Bearer {secret}"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            tokens = ["AUTH_OK" if ok else "AUTH_FAIL", *" gethere!"]
            for i, token in enumerate(tokens):
                event = {"choices": [{"index": 0, "delta": {"content": token}}]}
                if i == len(tokens) - 1:
                    event["usage"] = {"prompt_tokens": 12, "completion_tokens": len(tokens)}
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                time.sleep(0.005)
            self.wfile.write(b"data: [DONE]\n\n")

    with _serve(ThreadingHTTPServer(("127.0.0.1", 0), Upstream)) as upstream:
        cfg = ProxyConfig(
            upstream_url=f"http://127.0.0.1:{upstream.server_port}",
            api_key=secret,
            ca_cert=None,
            telemetry_path=run_dir / "world_state/telemetry/llm_telemetry.jsonl",
            inject_ttft_ms=inject_ttft_ms,
            throttle_tps=throttle_tps,
        )
        path = run_dir / "llm.sock"
        with _serve(UnixThreadingHTTPServer(str(path), make_handler(cfg))):
            try:
                yield path
            finally:
                path.unlink(missing_ok=True)
