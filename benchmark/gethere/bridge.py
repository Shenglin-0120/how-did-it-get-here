"""Host side of the fixed per-run Unix socket. No host shell or host path arguments."""

import base64
import hashlib
import json
import os
import socketserver
import struct
import subprocess as sp
import threading
import time
from pathlib import Path

from .match_clock import mono_ns as raw_ns

OUTPUT_LIMIT = 24000

# This code runs entirely under uid 10001 inside the offline agent. It has no
# access to credentials, the host clock file, game internals, logs or the judge.
IMAGE = r"""
import mmap,struct,sys,io
from PIL import Image
seq=stamp=0
if sys.argv[1]:
    im = Image.open(sys.argv[1])
    im.thumbnail((1920,1440))
    im = im.convert('RGB')
else:
    with open('/run/gethere/ipc/fb.shm','rb') as fh, mmap.mmap(fh.fileno(),0,access=mmap.ACCESS_READ) as f:
        for attempt in range(4):
            v=struct.unpack_from('<8I8Q',f)
            w,h,slot=v[2],v[3],v[9]
            assert (w,h)==(1280,720) and slot<4
            size=w*h*4; i=128+slot*size
            b=f[i:i+size]
            after=struct.unpack_from('<8I8Q',f)
            if after[8]-v[8]<3:
                seq,stamp=v[8],v[12]
                break
        else:
            raise RuntimeError('No consistent frame')
        im=Image.frombytes('RGB',(w,h),b,'raw','BGRX')
buf=io.BytesIO()
im.save(buf,'PNG',compress_level=1)
sys.stdout.buffer.write(struct.pack('<QQ', seq, stamp)+buf.getvalue())
"""


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(110)
        try:
            args = json.loads(self.rfile.readline(160000))
            with self.server.lock:
                result = self.server.action(args)
        except Exception as exc:
            result = {
                "isError": True,
                "content": [{"type": "text", "text": "Console error: " + type(exc).__name__}],
            }
        try:
            self.wfile.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass


class Bridge(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, agent, deadline, log, journal):
        self.cmd = [
            "docker",
            "exec",
            "--user",
            "10001:10001",
            "--workdir",
            "/workspace",
            "--env",
            "PYTHONPATH=/opt/sandbox_kit/python",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--env",
            "OPENBLAS_NUM_THREADS=1",
            agent,
        ]
        self.lock = threading.Lock()
        self.deadline = deadline
        self.log = log
        self.journal = journal
        self.archive = log.parent / "observations"
        self.archive.mkdir(mode=0o700, exist_ok=True)
        self.closed = False
        self.calls = self.pictures = 0
        self.archive_errors = 0
        self.last = 0
        super().__init__(str(path), Handler)
        if os.geteuid() == 0:
            os.chown(path, 1001, 1001)
        os.chmod(path, 0o600)
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def close(self):
        self.closed = True
        self.shutdown()
        self.server_close()
        with self.lock:
            pass
        Path(self.server_address).unlink(missing_ok=True)
        if self.archive_errors:
            raise OSError(f"{self.archive_errors} observation archive errors")

    def _save(self, call_id, suffix, data):
        """Keep payloads private. Only digests and error classes enter the journal."""
        path = self.archive / f"{call_id:05}.{suffix}"
        try:
            with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
                f.write(data)
        except OSError as exc:
            self.archive_errors += 1
            self.journal.emit(
                "observation_archive_error", call_id=call_id, artifact=suffix, reason=type(exc).__name__
            )
            return None
        return hashlib.sha256(data).hexdigest()

    def execute(self, argv, timeout, n):
        # Fixed target, user, workdir and argv. Bound output pulled back to host.
        with sp.Popen(self.cmd + argv, stdout=sp.PIPE, stderr=sp.STDOUT, stdin=sp.DEVNULL) as proc:
            watchdog = threading.Timer(
                timeout + 4, lambda: proc.kill() if proc.poll() is None else None
            )
            watchdog.daemon = True
            watchdog.start()
            try:
                b = proc.stdout.read(n + 1)
                if len(b) > n:
                    proc.kill()
                    return 1, b[:n] + b"\n[truncated at output limit]"
                return proc.wait(timeout=3), b
            finally:
                watchdog.cancel()
                if proc.poll() is None:
                    proc.kill()

    def action(self, args):
        start = raw_ns()
        if self.closed or start >= self.deadline:
            raise ValueError("Round ended")
        cmd = args.get("command") or ""
        path = args.get("image_path") or ""
        if (
            not isinstance(cmd, str)
            or len(cmd.encode()) > 110000
            or not isinstance(path, str)
            or len(path) > 2048
        ):
            raise ValueError("Bad arguments")
        timeout = max(1, min(90, int(args.get("timeout_s") or 30)))
        capture = bool(path or args.get("screen") or not cmd)
        self.calls += 1
        i = self.calls
        self.journal.current_call = i
        code = cmd.encode()
        self.journal.emit(
            "call_start",
            ns=start,
            call_id=i,
            cmd_bytes=len(code),
            sha256=self._save(i, "sh", code) if code else None,
        )
        rc, out, pic, png_hash, seq, stamp = 0, "", None, None, None, None
        truncated = False
        error = None
        try:
            if cmd:
                rc, b = self.execute(
                    ["/usr/bin/timeout", "-k", "1", str(timeout), "/bin/bash", "-c", cmd],
                    timeout,
                    OUTPUT_LIMIT,
                )
                truncated = len(b) > OUTPUT_LIMIT
                out = b.decode("utf-8", "replace")
                self.journal.emit("command_exit", call_id=i, exit=rc)
            if capture and not self.closed and raw_ns() < self.deadline:
                r, b = self.execute(
                    [
                        "/usr/bin/timeout",
                        "-k",
                        "1",
                        "7",
                        "/opt/venv/bin/python3",
                        "-I",
                        "-c",
                        IMAGE,
                        path,
                    ],
                    7,
                    7900000,
                )
                if not r and b[16:24] == b"\x89PNG\r\n\x1a\n":
                    seq, stamp = struct.unpack_from("<QQ", b)
                    png = b[16:]
                    pic = {
                        "type": "image",
                        "mimeType": "image/png",
                        "data": base64.b64encode(png).decode("ascii"),
                    }
                    png_hash = self._save(i, "png", png)
                    self.pictures += 1
                else:
                    truncated |= len(b) > 250
                    out += "\nImage error: " + b[:250].decode("utf-8", "replace")
        except Exception as exc:
            error = type(exc).__name__
            self.journal.emit("call_error", call_id=i, reason=error)
        finally:
            end = raw_ns()
            self.last = time.time()
            self.journal.current_call = None
            left = round(max(0, self.deadline - end) * 1e-9, 2)
            text = (
                f"Console error: {error}"
                if error
                else f"Remaining wall time {left} s | exit {rc}\n" + out
            )
            payload = text.encode("utf-8")
            event = dict(
                ts=self.last,
                i=i,
                start_ns=start,
                end_ns=end,
                ms=(end - start) // 10**6,
                left_s=left,
                has_command=bool(cmd),
                exit=rc,
                picture=pic is not None,
                cmd_bytes=len(code),
                frame_seq=seq or None,
                frame_ns=stamp or None,
                picture_origin=("agent_file" if path else "screen") if pic else None,
                png_sha256=png_hash,
                text_bytes=len(payload),
                text_sha256=self._save(i, "txt", payload),
                text_truncated=truncated,
            )
            self.journal.emit("call_end", ns=end, call_id=i, **event)
            with self.log.open("a") as f:
                print(json.dumps(event), file=f)
        content = [{"type": "text", "text": text}]
        if error:
            return {"isError": True, "content": content}
        if pic:
            content.append(pic)
        return {"content": content}
