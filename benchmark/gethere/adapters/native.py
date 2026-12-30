"""Trusted networked CLI under a private UID. Game commands stay behind io.sock."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import stat
import subprocess as sp
import tempfile
from pathlib import Path

from . import host

BINARIES = {
    "codex": "/usr/local/bin/codex",
    "agy": "/usr/local/bin/agy",
    "dsh": "/opt/dsh",
    **dict.fromkeys(host.CLAUDE_MODELS, "/usr/local/bin/claude"),
}
PYTHON = "/opt/venv/bin/python3"


def _settings(name, config):
    if name not in BINARIES:
        raise ValueError("Unsupported native CLI")
    if config.get("resume_mode") == "full":
        raise NotImplementedError("Native CLI state is not saved")
    if not config.get("credential_path") and not config.get("home"):
        raise ValueError("Specify credential_path or an explicit account home for the native CLI")
    return {"binary": BINARIES[name], "python": PYTHON, **config}


def preflight_cli(name, config):
    """Local presence only. Do not open login contents or contact any service."""
    config = _settings(name, config)
    model, _, files = host._options(name, config)
    if not files["login"].is_absolute() or not files["login"].is_file():
        raise FileNotFoundError(f"{name} requires an absolute login file")
    checks = {"python": Path(config["python"])}
    cli = files.get("cli")
    if not cli or not cli.is_absolute():
        raise ValueError("Expected an absolute CLI path")
    if name in host.MESSAGES_AGENTS:
        host._ca_cert(config)
    if name == "dsh":
        if not (cli / "node_modules/@deepseek-ai/dsh/lib/bin.js").is_file():
            raise FileNotFoundError("DSH release directory unavailable")
        checks["node"] = cli / "runtime/bin/node"
    else:
        if name not in host.CLAUDE_MODELS:
            host._proxy_env(config)
        checks.update(host._codex_sources(files) if name == "codex" else {name: cli})
    for program, path in checks.items():
        if not (
            path.is_absolute()
            and path.is_file()
            and path.stat().st_size
            and os.access(path, os.X_OK)
        ):
            raise FileNotFoundError(f"{program} missing, empty or not executable")
    return dict(
        ok=True,
        backend="native",
        model=model,
        auth_verified=False,
        supports_full_resume=False,
        **({"model_limits": host._dsh_limits(config)} if name == "dsh" else {}),
    )


def _private(stack, uid, directory):
    """Root owns the parent. Only the assigned group may traverse it."""
    path = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="gh-cli-", dir=directory)))
    os.chown(path, 0, uid)
    path.chmod(0o710)
    return path


def _profile(stack, uid):
    root = _private(stack, uid, "/tmp")
    for path in (root / "home", root / "tmp"):
        path.mkdir(mode=0o700)
        os.chown(path, uid, uid)
    return dict(
        PATH="/usr/local/bin:/usr/bin:/bin",
        HOME=str(root / "home"),
        TMPDIR=str(root / "tmp"),
        USER="agent",
        LOGNAME="agent",
        LANG="C.UTF-8",
        NO_PROXY="localhost,127.0.0.1",
        no_proxy="localhost,127.0.0.1",
    )


def _snapshot(source, dest, uid):
    # Both parent and file remain root-owned. The CLI cannot chmod or replace them.
    with source.open("rb") as src, dest.open("xb") as out:
        shutil.copyfileobj(src, out)
        os.fchown(out.fileno(), 0, uid)
        os.fchmod(out.fileno(), 0o440)


def _check_stage(stage):
    st = stage.stat()
    if os.geteuid() != 0 or st.st_uid != 0 or st.st_mode & 0o022:
        raise PermissionError("Expected a root runner and protected root-owned CLI stage")


class NativeCLI(host.CLIAdapter):
    def __init__(self, name, *, config, stage, logs, uid):
        if type(uid) is not int or not 0 < uid < 2**31:
            raise ValueError("Native CLI requires a dedicated non-root UID and GID")
        super().__init__(name, config=_settings(name, config), stage=stage, logs=logs)
        self.uid = uid
        self._resources = contextlib.ExitStack()

    def prepare(self):
        if self.cmd is not None or self.stopped:
            raise RuntimeError("Native CLI already prepared or closed")
        _check_stage(self.stage)
        check = preflight_cli(self.name, self.config)
        python = str(self.config["python"])
        # Importing siblings requires listdir. Keep the stage itself traverse-only.
        if self.name in host.MESSAGES_AGENTS:
            modules = self.stage / "modules"
            modules.mkdir()
            modules.chmod(0o755)
        sources = self._stage_files(python, self.stage, Path("modules"))
        self.launch = dict(
            cwd=self.stage / "workspace",
            user=self.uid,
            group=self.uid,
            extra_groups=[],
            start_new_session=True,
            umask=0o077,
        )
        # Probe as the actual CLI user, without credentials or an upstream proxy.
        with contextlib.ExitStack() as probe:
            env = _profile(probe, self.uid)
            probe_launch = dict(
                self.launch, env=env, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL
            )
            if self.name == "codex":
                for program, args in (
                    ("codex", ["--version"]),
                    (host.CODEX_HOST, ["--listen", "stdio"]),
                ):
                    sp.run([self.stage / program, *args], check=True, timeout=15, **probe_launch)
            else:
                # Root's os.access() cannot establish that this UID can traverse the bundle.
                cli = self.files["cli"]
                checks = [("-x", cli)]
                if self.name == "dsh":
                    checks = [
                        ("-x", cli / "runtime/bin/node"),
                        ("-r", cli / "node_modules/@deepseek-ai/dsh/lib/bin.js"),
                    ]
                for flag, path in checks:
                    if sp.run(["test", flag, path], timeout=5, **probe_launch).returncode:
                        raise PermissionError(
                            f"{self.name} installation inaccessible to the CLI user"
                        )
            host._probe_mcp(
                [python, "-I", "-B", "-u", self.stage / "mcp_stdio.py"], env=env, **self.launch
            )
        self._record(check, sources, tool_preflight="passed")
        self.cmd = [
            python, "-I", "-B", "-u", str(self.stage / "client.py"), host.cli_name(self.name)
        ]

    def start(self, *, prompt, deadline_ns, budget_s):
        if self.cmd is None or self.proc is not None or self.stopped:
            raise RuntimeError("Adapter not armed")
        st = (self.stage / "io.sock").lstat()
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != self.uid or st.st_mode & 0o077:
            raise PermissionError("Expected a private bridge socket owned by the CLI user")
        try:
            env = _profile(self._resources, self.uid)
            private = _private(self._resources, self.uid, "/dev/shm")
            _snapshot(self.files["login"], private / "login", self.uid)
            env["GETHERE_LOGIN"] = str(private / "login")
            if self.name != "codex":
                env["GETHERE_CLI"] = str(self.files["cli"])
            if self.name in host.MESSAGES_AGENTS:
                env["GETHERE_MODULES"] = str(self.stage / "modules")
                if "ca" in self.files:
                    _snapshot(self.files["ca"], private / "ca.pem", self.uid)
                env["GETHERE_CA"] = str(private / "ca.pem")
                if self.name == "dsh":
                    env["GETHERE_DSH_LIMITS"] = json.dumps(host._dsh_limits(self.config))
            else:
                env.update(host._proxy_env(self.config))
            self.launch["env"] = env
            super().start(prompt=prompt, deadline_ns=deadline_ns, budget_s=budget_s)
        except BaseException:
            self.close()
            raise

    def stop(self):
        if not self.stopped:
            self.stopped = True
            if self.proc:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGTERM)

    def close(self):
        try:
            self.stop()
            if self.proc:
                with contextlib.suppress(sp.TimeoutExpired):
                    self.proc.wait(timeout=3)
                # A CLI or MCP grandchild can outlive the client process.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait(timeout=5)
                if self.reader:
                    self.reader.join(timeout=2)
                self.proc = None
        finally:
            self._resources.close()
            if self.name == "codex" and self.cmd:
                for program in host._codex_sources(self.files):
                    (self.stage / program).unlink(missing_ok=True)
