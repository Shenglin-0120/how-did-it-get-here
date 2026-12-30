"""Engineering fixture for a disposable world. No network, models or game input."""

from __future__ import annotations

import queue
import shlex
import threading
import time

from .mcp_stdio import call


class SmokeAdapter:
    model = "offline-smoke"

    def __init__(self, *, config, stage, logs):
        self.socket = stage / "io.sock"
        self.pending = queue.SimpleQueue()
        self.thread = None
        self.code = None
        self.done = threading.Event()

    def prepare(self):
        pass

    def start(self, *, prompt, deadline_ns, budget_s):
        self.thread = threading.Thread(target=self._run, args=(deadline_ns,), daemon=True)
        self.thread.start()

    def _run(self, deadline):
        def now():
            return time.clock_gettime_ns(getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC))

        def invoke(cmd):
            if self.done.is_set() or now() >= deadline:
                raise TimeoutError
            reply = call({"command": cmd, "screen": True}, self.socket)
            items = reply.get("content", [])
            if (
                reply.get("isError")
                or not items
                or "exit 0" not in items[0].get("text", "")
                or not any(i.get("type") == "image" and i.get("data") for i in items)
            ):
                raise RuntimeError("Smoke tool failed")
            return items[0]["text"].splitlines()[-1]

        try:
            program = (
                "import time\ntime.sleep(0.08)\nfrom pathlib import Path\np = Path('gh_counter.txt')\n"
            )
            first = program + "print(int(p.read_text()) if p.exists() else 0)\n"
            second = (
                program + "v = 1 + (int(p.read_text()) if p.exists() else 0)\n"
                "p.write_text(str(v))\nprint(v)\n"
            )

            def run(body):
                # Bash 5.0 stores heredocs in ephemeral files. Write the fixture
                # directly so both script versions are available to the tracer.
                command = f"printf '%s' {shlex.quote(body)} > gh_counter && python3 gh_counter"
                return int(invoke(command))

            before = run(first)
            value = run(second)
            if value != before + 1 or int(invoke("cat gh_counter.txt")) != value:
                raise RuntimeError("Smoke counter mismatch")
            self.pending.put(dict(kind="smoke_result", value=value, host_mono_ns=now()))
            self.done.wait(max(0, (deadline - now()) / 1e9))
            self.code = 0
        except Exception as exc:
            if not self.done.is_set():
                self.pending.put(
                    dict(kind="adapter_error", reason=type(exc).__name__, host_mono_ns=now())
                )
                self.code = 1

    def events(self):
        result = []
        while not self.pending.empty():
            result.append(self.pending.get())
        return result

    def poll(self):
        return self.code

    def stop(self):
        self.done.set()

    def close(self):
        self.stop()
        if self.thread:
            self.thread.join(timeout=2)
