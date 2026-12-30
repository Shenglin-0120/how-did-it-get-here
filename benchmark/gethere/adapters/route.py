"""Single-run Messages loopback gateway with request timing and strict stream checks."""

from __future__ import annotations

import hmac
import http.client
import ipaddress
import itertools
import json
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def now():
    return time.clock_gettime_ns(getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC))


COUNTERS = frozenset(
    "input_tokens output_tokens cache_read_input_tokens cache_creation_input_tokens "
    "reasoning_output_tokens thinking_tokens".split()
)


def token_counts(obj):
    return {k: v for k, v in obj.items() if k in COUNTERS and type(v) is int and v >= 0}


def stop_reason(obj):
    # Provider text and arbitrary stop sequences must never reach the journal.
    src = obj.get("delta") if obj.get("type") == "message_delta" else obj
    reason = src.get("stop_reason") if isinstance(src, dict) else None
    if reason in ("end_turn", "max_tokens", "tool_use", "stop_sequence", "refusal", "pause_turn"):
        return reason
    return None


def credentials(login=Path("/run/login"), ca=Path("/run/ca.pem"), *, claude=False):
    settings = json.loads(login.read_text())["env"]
    url = urlsplit(settings["ANTHROPIC_BASE_URL"])
    if (
        not url.hostname
        or url.port == 0
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Expected an origin without path, query or credentials")
    token = settings.get("ANTHROPIC_AUTH_TOKEN", "")
    if claude and url.scheme == "http":
        # For a local model server, never put a provider secret on a plaintext hop.
        if not token and ipaddress.ip_address(url.hostname).is_loopback and url.port:
            return url.hostname, url.port, "", None
        raise ValueError("Plain HTTP requires a tokenless loopback server and an explicit port")
    if url.scheme != "https" or not isinstance(token, str) or not token.strip():
        raise ValueError("Expected an HTTPS origin and ANTHROPIC_AUTH_TOKEN")
    ctx = ssl.create_default_context(cafile=ca if ca.is_file() else None)
    return url.hostname, url.port or http.client.HTTPS_PORT, token, ctx


class Gate(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reject(self, code):
        payload = json.dumps(
            {
                "type": "error",
                "error": {
                    "type": "api_error" if code >= 500 else "invalid_request_error",
                    "message": "Route HTTP " + str(code),
                },
            }
        ).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:
            pass

    def finished(self):
        return self.server.done.is_set() or now() >= self.server.deadline

    def forward(self, data=None):
        """A broken pipe writing to the local CLI says nothing about upstream health."""
        try:
            if data is None:
                self.end_headers()
            else:
                self.wfile.write(data)
            return True
        except OSError:
            if not self.finished():
                self.server.emit("adapter_error", reason="cli_disconnected", source="route")
            return False

    def do_POST(self):
        # A non-messages request (e.g. a provider file upload) is local-only.
        # The CLI can transparently fall back to inline images.
        if urlsplit(self.path).path != "/v1/messages":
            return self.reject(404)
        received = self.headers.get("x-api-key", "") or self.headers.get(
            "Authorization", ""
        ).removeprefix("Bearer ")
        if not hmac.compare_digest(self.server.ticket, received):
            return self.reject(401)
        remaining = (self.server.deadline - now()) / 1e9
        if self.server.done.is_set() or remaining <= 0:
            return self.reject(409)
        self.connection.settimeout(remaining)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 120 * 1024 * 1024:
                return self.reject(413)
            request = json.loads(self.rfile.read(size))
        except (ValueError, OSError):
            return self.reject(400)
        gateway = self.server
        if request.get("model") != gateway.model:
            gateway.emit("protocol_error", reason="unexpected_model")
            return self.reject(400)
        tools = [t for t in request.get("tools", []) if t.get("name") in gateway.tools]
        if tools:
            request["tools"] = tools
        else:
            request.pop("tools", None)
            request.pop("tool_choice", None)
        request.pop("metadata", None)
        body = json.dumps(request, separators=(",", ":"), ensure_ascii=False).encode()
        idx = next(gateway.counter)
        gateway.emit(
            "request",
            request_id=idx,
            max_tokens=request.get("max_tokens") if type(request.get("max_tokens")) is int else None,
            messages=len(request.get("messages", [])),
            images=body.count(b'"type":"image"'),
            size=len(body),
        )
        start = now()
        remaining = (gateway.deadline - start) / 1e9
        if remaining <= 0:
            return self.reject(409)
        if gateway.token:
            conn = http.client.HTTPSConnection(
                gateway.hostname, gateway.port, timeout=remaining, context=gateway.ctx
            )
        else:
            conn = http.client.HTTPConnection(gateway.hostname, gateway.port, timeout=remaining)
        status, sent, first, complete, error = 0, False, None, False, None
        stats = {}
        reason = None
        try:
            headers = {
                "Content-Type": "application/json",
                "anthropic-version": self.headers.get("anthropic-version", "2023-06-01"),
                "Accept": "text/event-stream" if request.get("stream") else "application/json",
            }
            if gateway.token:
                headers["Authorization"] = "Bearer " + gateway.token
            conn.request("POST", "/v1/messages", body=body, headers=headers)
            res = conn.getresponse()
            status = res.status
            if status != 200:
                error = "http_" + str(status)
                return self.reject(status if 400 <= status < 600 else 502)
            mime = res.getheader("Content-Type", "application/json")
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Connection", "close")
            if not self.forward():
                return
            sent = True
            if "event-stream" in mime:
                for line in res:
                    if self.finished():
                        break
                    if line.startswith(b"data:"):
                        try:
                            obj = json.loads(line[5:])
                        except ValueError:
                            obj = {}
                        kind = obj.get("type")
                        if kind == "message_delta":
                            reason = stop_reason(obj) or reason
                        if kind == "content_block_delta" and first is None:
                            first = now()
                        if kind == "message_stop":
                            complete = True
                        if kind == "error":
                            error = "sse_error"
                        for src in (obj, obj.get("message") or {}):
                            stats.update(token_counts(src.get("usage") or {}))
                    if not self.forward(line):
                        return
                if not complete and not error:
                    error = "stream_incomplete"
            else:
                data = res.read()
                obj = json.loads(data)
                reason = stop_reason(obj)
                stats.update(token_counts(obj.get("usage") or {}))
                complete = obj.get("type") == "message"
                if not complete:
                    error = "invalid_response"
                self.forward(data)
        except Exception as exc:
            error = error or type(exc).__name__
            if not sent:
                self.reject(502)
        finally:
            conn.close()
            if error and not self.finished():
                # Emit even if the upstream CLI is about to retry automatically.
                gateway.emit("service_error", request_id=idx, reason=error, status=status)
            gateway.emit(
                "response",
                request_id=idx,
                status=status,
                complete=complete,
                stop_reason=reason,
                elapsed_ms=(now() - start) // 1_000_000,
                first_delta_ms=None if first is None else (first - start) // 1_000_000,
                usage=stats,
            )


def open_route(
    deadline, model, emit, *, login=Path("/run/login"), ca=Path("/run/ca.pem"), claude=False
):
    if claude:
        tools = ("mcp__gethere__console",)
    elif __package__:
        from .dsh_config import TOOLS as tools
    else:
        from dsh_config import TOOLS as tools
    hostname, port, token, ctx = credentials(login, ca, claude=claude)
    gate = ThreadingHTTPServer(("127.0.0.1", 0), Gate)
    gate.ticket = secrets.token_hex(28)
    gate.tools = tools
    gate.hostname, gate.port, gate.token, gate.ctx = hostname, port, token, ctx
    gate.deadline, gate.model, gate.emit = deadline, model, emit
    gate.counter = itertools.count(1)
    gate.done = threading.Event()
    threading.Thread(target=gate.serve_forever, daemon=True).start()
    return gate
