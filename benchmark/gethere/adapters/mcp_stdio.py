"""Only expose generic commands and images from the current isolated game container."""

import json
import socket
import sys
import time
from pathlib import Path

endpoint = Path(__file__).with_name("io.sock")
tools = [
    {
        "name": "console",
        "description": (
            "Run Bash in the isolated /workspace. Omit command to get the current screen. "
            "Raw keyboard, mouse, framebuffer and audio devices are in /run/gethere/ipc/. "
            "See /opt/sandbox_kit/SANDBOX_GUIDE.md for the device protocol. "
            "Returns remaining seconds, exit status and the first 24000 bytes of combined "
            "stdout and stderr. Output truncation does not stop the command."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Optional Bash command, up to 131071 UTF-8 bytes.",
                },
                "screen": {
                    "type": "boolean",
                    "description": "Also return the latest raw RGB screen as a PNG.",
                },
                "timeout_s": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional shorter timeout in seconds. Defaults to the remaining round time.",
                },
                "image_path": {
                    "type": "string",
                    "description": "Optional path to an image you made in the game sandbox. Returns this image in place of the screen.",
                },
            },
            "additionalProperties": False,
        },
    }
]


def call(args, path=endpoint, *, deadline_ns=None):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(10)
        s.connect(str(path))
        s.sendall(json.dumps(args, ensure_ascii=False).encode() + b"\n")
        # The host bounds the command. Leave time to transmit its final response.
        wait = None
        if deadline_ns is not None:
            now = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
            wait = max(0, deadline_ns - now) / 1e9 + 10
        s.settimeout(wait)
        return json.loads(s.makefile("rb").readline(12000000))


if __name__ == "__main__":
    deadline = int(sys.argv[2]) if len(sys.argv) > 2 else None
    for raw in sys.stdin.buffer:
        req = json.loads(raw)
        if "id" not in req:
            continue
        m = req.get("method")
        p = req.get("params", {})
        ans = {"jsonrpc": "2.0", "id": req["id"]}
        if m == "initialize":
            ans["result"] = {
                "protocolVersion": p.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gethere", "version": "1.0"},
            }
        elif m == "tools/list":
            ans["result"] = {"tools": tools}
        elif m == "tools/call" and p.get("name") == "console":
            try:
                ans["result"] = call(p.get("arguments", {}), deadline_ns=deadline)
            except (OSError, ValueError):
                ans["result"] = {
                    "isError": True,
                    "content": [{"type": "text", "text": "Console transport error"}],
                }
        elif m in ("resources/list", "resources/templates/list", "prompts/list"):
            ans["result"] = {m.split("/")[0] if "templates" not in m else "resourceTemplates": []}
        elif m == "ping":
            ans["result"] = {}
        else:
            ans["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(ans, separators=(",", ":")), flush=True)
        if m == "tools/list" and len(sys.argv) >= 2:
            # Optional readiness signal in the CLI container's private tmpfs.
            Path(sys.argv[1]).touch()
