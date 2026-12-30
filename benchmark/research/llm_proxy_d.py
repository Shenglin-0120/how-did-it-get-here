#!/usr/bin/env python3
"""
llm_proxy_d: Trusted Host LLM Inference Telemetry & Latency-Injection Proxy.
  - Listens on a Unix Domain Socket (mounted into untrusted agent sandbox)
    AND/OR loopback TCP port.
  - Strict route allowlist (/v1/chat/completions, /v1/messages, /v1/models):
    prevents arbitrary SSRF / internet exfiltration from sandbox.
  - Injects real API Key ONLY in trusted host memory (never exposed to sandbox).
  - Records CLOCK_MONOTONIC_RAW TTFT, decode tok/s, and token counts to
    llm_telemetry.jsonl (GetHere 1.0 telemetry).
  - Supports GetHere 2.0 Inference Speed Scaling hooks:
      --inject-ttft-ms <ms>   : artificial pre-first-token delay
      --throttle-tps <tok/s>  : artificial streaming decode speed cap
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ALLOWED_PATHS = {"/v1/chat/completions", "/v1/messages", "/v1/models", "/health"}
MAX_BODY_BYTES = 32 * 1024 * 1024  # 32 MiB cap prevents sandbox OOM DoS against host proxy
CLIENT_READ_TIMEOUT_S = 60.0


def mono_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


class UnixThreadingHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_UNIX
    allow_reuse_address = True

    def server_bind(self) -> None:
        if os.path.exists(self.server_address):
            os.unlink(self.server_address)
        super().server_bind()
        os.chmod(self.server_address, 0o666)


class ProxyConfig:
    def __init__(
        self,
        upstream_url: str,
        api_key: str,
        ca_cert: str | None,
        telemetry_path: Path,
        inject_ttft_ms: float = 0.0,
        throttle_tps: float = 0.0,
    ) -> None:
        self.parsed = urllib.parse.urlparse(upstream_url.rstrip("/"))
        self.api_key = api_key
        self.ssl_ctx: ssl.SSLContext | None = None
        if self.parsed.scheme == "https":
            self.ssl_ctx = ssl.create_default_context(cafile=ca_cert if ca_cert else None)
        self.telemetry_path = telemetry_path
        self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        self.inject_ttft_ms = inject_ttft_ms
        self.throttle_tps = throttle_tps
        self.log_lock = threading.Lock()
        self.req_counter = 0

    def log_record(self, rec: dict[str, Any]) -> None:
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with self.log_lock:
            with self.telemetry_path.open("a", encoding="utf-8") as f:
                f.write(line)


def make_handler(cfg: ProxyConfig) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = CLIENT_READ_TIMEOUT_S

        def setup(self) -> None:
            super().setup()
            self.request.settimeout(CLIENT_READ_TIMEOUT_S)

        def log_message(self, fmt: str, *args: Any) -> None:
            pass  # quiet stdout; telemetry is logged structurally

        def _reject(self, code: int, msg: str) -> None:
            body = json.dumps({"error": msg}).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path == "/health":
                body = json.dumps(
                    {
                        "ok": True,
                        "inject_ttft_ms": cfg.inject_ttft_ms,
                        "throttle_tps": cfg.throttle_tps,
                        "ts_ns": mono_ns(),
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path not in ALLOWED_PATHS:
                self._reject(403, f"route_not_allowed:{path}")
                return
            self._forward("GET", path, b"")

        def do_POST(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path not in ALLOWED_PATHS:
                self._reject(403, f"route_not_allowed:{path}")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._reject(400, "invalid_content_length")
                return
            if length < 0:
                self._reject(400, "negative_content_length")
                return
            if length > MAX_BODY_BYTES:
                self._reject(413, f"payload_too_large:{length}>{MAX_BODY_BYTES}")
                return
            body = self.rfile.read(length) if length > 0 else b""
            self._forward("POST", path, body)

        def _forward(self, method: str, path: str, body: bytes) -> None:
            req_ns = mono_ns()
            with cfg.log_lock:
                cfg.req_counter += 1
                req_id = cfg.req_counter

            model_req = ""
            is_stream = False
            if body:
                try:
                    j = json.loads(body.decode("utf-8"))
                    model_req = str(j.get("model", ""))
                    is_stream = bool(j.get("stream", False))
                except Exception:
                    pass

            if cfg.inject_ttft_ms > 0 and method == "POST":
                time.sleep(cfg.inject_ttft_ms / 1000.0)

            host = cfg.parsed.hostname or "127.0.0.1"
            port = cfg.parsed.port or (443 if cfg.parsed.scheme == "https" else 80)
            up_path = (cfg.parsed.path.rstrip("/") + path) if cfg.parsed.path else path

            out_headers: dict[str, str] = {
                "Host": cfg.parsed.netloc,
                "Content-Type": self.headers.get("Content-Type", "application/json"),
            }
            if path == "/v1/messages":
                out_headers["x-api-key"] = cfg.api_key
                out_headers["anthropic-version"] = self.headers.get("anthropic-version", "2023-06-01")
                if self.headers.get("anthropic-beta"):
                    out_headers["anthropic-beta"] = self.headers["anthropic-beta"]
            else:
                out_headers["Authorization"] = f"Bearer {cfg.api_key}"

            conn: http.client.HTTPConnection
            if cfg.parsed.scheme == "https":
                conn = http.client.HTTPSConnection(host, port, timeout=300, context=cfg.ssl_ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=300)

            first_byte_ns = 0
            status = 502
            bytes_out = 0
            sse_chunks = 0
            usage: dict[str, Any] = {}

            try:
                conn.request(
                    method, up_path, body=body if method == "POST" else None, headers=out_headers
                )
                resp = conn.getresponse()
                status = resp.status

                if is_stream and status == 200:
                    self.send_response(status)
                    self.send_header(
                        "Content-Type", resp.getheader("Content-Type", "text/event-stream")
                    )
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()

                    while True:
                        line = resp.readline()
                        if not line:
                            break
                        if first_byte_ns == 0:
                            first_byte_ns = mono_ns()
                        bytes_out += len(line)
                        if line.startswith(b"data:"):
                            sse_chunks += 1
                            if cfg.throttle_tps > 0:
                                time.sleep(1.0 / cfg.throttle_tps)
                            # Best-effort parse final usage object from SSE chunk
                            if b'"usage"' in line:
                                try:
                                    ev = json.loads(line[5:].strip())
                                    if isinstance(ev.get("usage"), dict):
                                        usage.update(ev["usage"])
                                    elif isinstance((ev.get("message") or {}).get("usage"), dict):
                                        usage.update(ev["message"]["usage"])
                                except Exception:
                                    pass
                        self.wfile.write(f"{len(line):x}\r\n".encode("ascii") + line + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                else:
                    raw = resp.read()
                    first_byte_ns = mono_ns()
                    bytes_out = len(raw)
                    try:
                        rj = json.loads(raw.decode("utf-8"))
                        if isinstance(rj.get("usage"), dict):
                            usage = rj["usage"]
                    except Exception:
                        pass
                    self.send_response(status)
                    self.send_header("Content-Type", resp.getheader("Content-Type", "application/json"))
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
            except Exception as e:
                self._reject(502, f"upstream_error:{e}")
            finally:
                conn.close()

            end_ns = mono_ns()
            if first_byte_ns == 0:
                first_byte_ns = end_ns
            ttft_ms = (first_byte_ns - req_ns) / 1e6
            total_ms = (end_ns - req_ns) / 1e6
            decode_s = max((end_ns - first_byte_ns) / 1e9, 1e-6)
            out_tok = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            in_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            decode_tps = (
                round(out_tok / decode_s, 2)
                if (is_stream and out_tok > 0)
                else (round(out_tok / max(total_ms / 1000.0, 1e-6), 2) if out_tok > 0 else 0.0)
            )
            cfg.log_record(
                {
                    "req_id": req_id,
                    "req_ts_ns": req_ns,
                    "first_token_ts_ns": first_byte_ns,
                    "end_ts_ns": end_ns,
                    "method": method,
                    "path": path,
                    "model": model_req,
                    "stream": is_stream,
                    "status": status,
                    "ttft_ms": round(ttft_ms, 2),
                    "total_ms": round(total_ms, 2),
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "sse_chunks": sse_chunks,
                    "decode_tps": decode_tps,
                    "bytes_out": bytes_out,
                    "inject_ttft_ms": cfg.inject_ttft_ms,
                    "throttle_tps": cfg.throttle_tps,
                }
            )

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="GetHere Trusted LLM Proxy with TTFT/TPOT Telemetry")
    ap.add_argument("--unix-sock", default="", help="Unix socket path to listen on")
    ap.add_argument("--tcp-port", type=int, default=0, help="Optional loopback TCP port")
    ap.add_argument("--upstream", required=True, help="Upstream base URL (e.g. https://...)")
    ap.add_argument("--key-file", default="", help="Path to API key file (read in memory only)")
    ap.add_argument("--key-env", default="GETHERE_UPSTREAM_KEY", help="Fallback env var for API key")
    ap.add_argument("--ca-cert", default="", help="Optional custom CA certificate path")
    ap.add_argument("--telemetry-log", required=True, help="JSONL telemetry output path")
    ap.add_argument("--inject-ttft-ms", type=float, default=0.0)
    ap.add_argument("--throttle-tps", type=float, default=0.0)
    args = ap.parse_args()

    api_key = ""
    if args.key_file and Path(args.key_file).exists():
        api_key = Path(args.key_file).read_text(encoding="utf-8").strip()
    elif os.environ.get(args.key_env):
        api_key = os.environ[args.key_env].strip()

    cfg = ProxyConfig(
        upstream_url=args.upstream,
        api_key=api_key,
        ca_cert=args.ca_cert or None,
        telemetry_path=Path(args.telemetry_log),
        inject_ttft_ms=args.inject_ttft_ms,
        throttle_tps=args.throttle_tps,
    )
    handler = make_handler(cfg)

    servers = []
    if args.unix_sock:
        Path(args.unix_sock).parent.mkdir(parents=True, exist_ok=True)
        srv_u = UnixThreadingHTTPServer(args.unix_sock, handler)
        servers.append(srv_u)
        print(f"[llm_proxy_d] Listening unix={args.unix_sock} -> {args.upstream}", flush=True)
    if args.tcp_port > 0:
        srv_t = ThreadingHTTPServer(("127.0.0.1", args.tcp_port), handler)
        servers.append(srv_t)
        print(f"[llm_proxy_d] Listening tcp=127.0.0.1:{args.tcp_port} -> {args.upstream}", flush=True)
    if not servers:
        raise SystemExit("Provide --unix-sock and/or --tcp-port")

    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for t in threads:
        t.start()
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        for s in servers:
            s.shutdown()


if __name__ == "__main__":
    main()
