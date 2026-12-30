"""One authoritative runtime for development fixtures, single trials and continuations."""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess as sp
import sys
import threading
import traceback
from pathlib import Path

from . import adapters
from .bridge import Bridge
from .checkpoints import create_checkpoint, restore_checkpoint, verify_checkpoint
from .evidence import Journal, atomic, digest, timeline
from .health import DEFAULTS, Monitor, gpu
from .match_clock import (
    STOP_MANUAL,
    STOP_TARGET_REACHED,
    STOP_TIMEOUT,
    MatchClock,
    mono_ns,
)
from .orchestrator import start_run, stop_run
from .outcomes import INTERRUPTIONS, SCORED, outcome, verdict
from .provenance import Workspace, sandbox_scope
from .recording import RECORDING_BYTES_PER_SECOND, Recorder, probe_codec, recording_profile
from .seed_manager import MARKER, local_template, parse_seed
from .usage import TokenMeter
from .world_data import check_world

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = ROOT / "configs/candidate.json"
FREEZE = "a4432214db16746fbec3f5a2800dd5d2b2ed3e3af30006fb14ee9996d84eb479"
MAX_SLOTS = 5
WORLDS = frozenset(f"S{i:02}" for i in range(1, 6))
WORLD = "gethere-world:runtime-v1"
AGENT = "gethere-agent:latest"
STATUS_ERRORS = {
    "service_error": "INVALID_SERVICE",
    "protocol_error": "INVALID_PROTOCOL",
    "adapter_error": "INVALID_ENV",
}
GRAPH = ROOT / "data/advancement_graph_26.4.1.json"


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(Path(path).read_bytes())


def recording_space(seconds, jobs=1):
    return DEFAULTS["reserve_bytes"] + jobs * seconds * RECORDING_BYTES_PER_SECOND


def target_prompt(target):
    node = read(GRAPH)["nodes"][target]
    return f"Complete the Minecraft advancement “{node['title_en']}”."


def plan(config=CANDIDATES, agents=None, *, raw=None):
    if raw is None:
        raw = Path(config).read_bytes()
    spec = json.loads(raw)
    if agents is None:
        agents = spec.get("agents", adapters.DEFAULT_AGENTS)
    if spec["minecraft_java"] != "26.4.1":
        raise ValueError("Wrong version")
    nodes = read(GRAPH)["nodes"]
    tasks = spec["targets"]
    worlds = spec["world_ids"]
    group = spec.get("group", "acceptance")
    if group not in {"primary", "acceptance"}:
        raise ValueError("Unknown trial group")
    # Scoring is opt-in and bound to the exact bytes used to generate the plan.
    if group == "primary":
        if spec.get("status") != "frozen":
            raise ValueError("Primary trials require a frozen plan")
        scope = {"primary_sha256": hashlib.sha256(raw).hexdigest()}
    else:
        scope = {"acceptance": True}
    if not worlds or len(set(worlds)) != len(worlds) or not set(worlds) <= WORLDS:
        raise ValueError("Only distinct frozen worlds S01-S05")
    if type(spec["wall_seconds_per_trial"]) is not int or spec["wall_seconds_per_trial"] < 1:
        raise ValueError("Invalid wall budget")
    if not tasks or len(set(t["id"] for t in tasks)) != len(tasks):
        raise ValueError("Empty or repeated tasks")
    if not agents or len(set(agents)) != len(agents) or "smoke" in agents:
        raise ValueError("Use distinct, non-development adapters")
    if "agents" in spec and list(agents) != spec["agents"]:
        raise ValueError("Agent order differs from the experiment manifest")
    models = spec.get("models")
    if "models" in spec and (
        not isinstance(models, dict)
        or set(models) != set(agents)
        or not all(isinstance(m, str) and m.strip() for m in models.values())
    ):
        raise ValueError("Specify one model ID for each system in the manifest")
    if spec.get("world_manifest_sha256", FREEZE) != FREEZE:
        raise ValueError("Experiment requires a different world set")
    for t in tasks:
        if t["title_en"] != nodes[t["id"]]["title_en"]:
            raise ValueError("Wrong advancement title")
    schedule = spec.get("schedule", "shared")
    if schedule not in ("shared", "per_agent"):
        raise ValueError("Unknown schedule")
    # Independent lanes follow the manifest exactly. Shared batches rotate pairings.
    ordered = schedule == "per_agent"
    trials = [
        dict(
            target=tasks[i if ordered else (i + j) % len(tasks)]["id"],
            world_id=w,
            agent=agent if ordered else agents[(j + k + i) % len(agents)],
            budget_s=spec["wall_seconds_per_trial"],
            **scope,
        )
        for i in range(len(tasks))
        for j, w in enumerate(worlds)
        for k, agent in enumerate(agents)
    ]
    if models:
        for trial in trials:
            trial["expected_model"] = models[trial["agent"]]
    return trials


def validate_templates(base):
    root = base / "eval_worlds_v1"
    release = root / "release"
    if digest(release / "freeze.json") != FREEZE:
        raise ValueError("Frozen world manifest changed")
    # Run the original release's full offline validator, with no model or game process.
    result = sp.check_output(
        [sys.executable, "-B", str(release / "verify.py"), str(root / "frozen/templates")], timeout=40
    )
    return {w["id"]: w for w in json.loads(result)}


def validate_play_world(base, world, wid):
    if wid == "DEV42":
        return
    if wid in WORLDS:
        manifest = read(base / "eval_worlds_v1/release/freeze.json")
        expected = next(s["seed"] for s in manifest["worlds"] if s["id"] == wid)
    else:
        expected = custom_seed(wid)
    check_world(world, expected)


def cpu_layout(allowed, spec=None):
    """Resolve a stable layout before narrowing the controller's CPU affinity."""
    if spec is None:
        ids = sorted(allowed)
        count = min(MAX_SLOTS, (len(ids) - 1) // 4)
        if count < 1:
            raise ValueError("Default layout needs five logical CPUs. Configure cpu in --settings.")
        spec = {
            "control": ids[4 * count : 4 * count + 4],
            "slots": [{"world": ids[i : i + 3], "agent": [ids[i + 3]]} for i in range(0, 4 * count, 4)],
        }
    used = set()

    def claim(group):
        if not isinstance(group, list) or not group:
            raise ValueError("Expected a nonempty list of CPU IDs")
        for cpu in group:
            if type(cpu) is not int or cpu not in allowed or cpu in used:
                raise ValueError("CPU IDs must be available and disjoint")
            used.add(cpu)
        return ",".join(map(str, group))

    claim(spec["control"])
    if not 1 <= len(spec["slots"]) <= MAX_SLOTS:
        raise ValueError("Invalid number of CPU slots")
    pairs = [(claim(s["world"]), claim(s["agent"])) for s in spec["slots"]]
    return set(spec["control"]), pairs


@contextlib.contextmanager
def slots_locked(base, slots, cpu=None):
    before = os.sched_getaffinity(0)
    control, pairs = cpu_layout(before, cpu)
    if any(not 0 <= slot < len(pairs) for slot in slots):
        raise ValueError(
            f"Only {len(pairs)} CPU slots available. Adjust --settings or reduce concurrency."
        )
    with contextlib.ExitStack() as stack:
        os.sched_setaffinity(0, control)
        stack.callback(os.sched_setaffinity, 0, before)
        for slot in sorted(set(slots)):
            f = stack.enter_context((base / f"slot-{slot}.lock").open("a"))
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield pairs


def preflight(base, slots, pairs):
    """One live DEV42-only motion test for the exact slot layout with recorder on."""
    out = base / ("preflight_" + secrets.token_hex(6) + ".json")
    cmd = [
        sys.executable,
        "-B",
        str(ROOT / "scripts/preflight_concurrency.py"),
        "--runtime",
        "--base-dir",
        str(base),
        "--server-mode",
        "dedicated",
        "--render-mode",
        "gpu",
        "--world-mem",
        "8g",
        "--agent-mem",
        "4g",
        "--seed-dir",
        str(local_template(base)),
        "--slot-cpus",
        ";".join("|".join(pairs[i]) for i in slots),
        "--concurrency",
        str(len(slots)),
        "--out",
        str(out),
    ]
    with out.with_suffix(".log").open("x") as log:
        sp.run(cmd, check=True, stdout=log, stderr=sp.STDOUT)
    report = read(out)
    if not report["all_healthy"] or len(report["slots"]) != len(slots):
        raise RuntimeError(f"DEV42 preflight failed: {out}")
    return out


def environment(base, name, config, slot, budget, preflight_path, cpu_pair, *, backend="docker"):
    if backend == "native":
        from .backends.native import check_adapter

        info = check_adapter(name, config)
    elif backend == "docker":
        info = adapters.preflight(name, config)
    else:
        raise ValueError("Unknown execution backend")
    if info.get("ok") is False:
        raise RuntimeError("Adapter failed readiness check")
    if not cpu_pair or not 0 <= slot < MAX_SLOTS or not isinstance(budget, int) or budget < 1:
        raise ValueError("Invalid slot or budget")
    if preflight_path:
        r = read(preflight_path)
        if r.get("backend", "docker") != backend:
            raise ValueError("Preflight backend mismatch")
        verified = [
            x["recording"]
            for x in r["slots"]
            if (x["world_cpus"], x["agent_cpus"]) == cpu_pair
            and x["health_verdict"] == "HEALTHY"
            and x.get("recording", {}).get("ok")
        ]
        if not r["all_healthy"] or len(verified) != 1:
            raise ValueError("Unverified CPU slot")
        recording = recording_profile(verified[0].get("codec"))
        if any(verified[0].get(k) != v for k, v in recording.items()):
            raise ValueError("Preflight recording profile mismatch")
    elif name == "smoke":
        recording = recording_profile(probe_codec())
    else:
        raise ValueError("Missing active preflight")
    free = shutil.disk_usage(base).free
    if free < recording_space(budget):
        raise OSError("Insufficient space for one recording and reserve")
    load = gpu()
    if not load or not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")):
        raise RuntimeError("Missing GPU or encoder")
    if backend == "docker":
        ids = sp.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", WORLD, AGENT], text=True, timeout=10
        ).split()
        platform = {"images": dict(zip(["world", "agent"], ids, strict=True))}
    else:
        platform = {"backend": "native", "kernel": os.uname().release}
    return dict(
        **platform,
        adapter=info,
        recording=recording,
        host_gpu=load,
        free_bytes=free,
        slot=slot,
        control_cpus=sorted(os.sched_getaffinity(0)),
        world_cpus=cpu_pair[0],
        agent_cpus=cpu_pair[1],
        policy=DEFAULTS,
        preflight=preflight_path.name if preflight_path else None,
        preflight_sha256=digest(preflight_path) if preflight_path else None,
        code={str(p.relative_to(ROOT)): digest(p) for p in (ROOT / "gethere").rglob("*.py")},
    )


def custom_seed(wid):
    """A canonical ID carries the seed unchanged across traces and continuations."""
    if not isinstance(wid, str) or not wid.startswith("seed:"):
        raise ValueError("Expected a local seed ID")
    seed = parse_seed(wid.removeprefix("seed:"))
    if wid != f"seed:{seed}":
        raise ValueError("Noncanonical seed ID")
    return seed


def validate_world(agent, wid):
    if agent == "smoke":
        if wid != "DEV42":
            raise ValueError("Smoke tests require DEV42")
    elif wid not in WORLDS:
        custom_seed(wid)


def recording_complete(stats):
    return bool(
        stats.get("ok")
        and stats.get("segments")
        and stats.get("captured_frames")
        and stats.get("audio_samples")
        and stats.get("end_ns")
        and stats["end_ns"] - stats.get("last_frame_ns", 0) <= 250_000_000
        and not any(
            stats.get(key)
            for key in (
                "dropped_frames",
                "source_seq_gaps",
                "queue_overflows",
                "blank_frames",
                "audio_missing_samples",
                "audio_underruns",
            )
        )
    )


def resume_spec(checkpoint, additional_s, mode="fresh", agent=None):
    cp = Path(checkpoint)
    fingerprint = digest(cp / "manifest.json")
    if cp.name == "checkpoint" and (cp.parent / "status.json").is_file():
        if fingerprint != read(cp.parent / "status.json").get("checkpoint_sha256"):
            raise ValueError("Checkpoint differs from the final parent record")
    manifest = verify_checkpoint(cp, expected_sha256=fingerprint)
    meta = manifest["metadata"]
    if mode != "fresh" or mode not in manifest["resume_modes"]:
        raise ValueError("Only fresh continuation is supported")
    if meta.get("target") in manifest["baseline"]["completed_ids"]:
        raise ValueError("Target already reached in parent")
    if meta.get("outcome", "").startswith("INVALID") or meta.get("outcome") in (
        "CLI_ERROR",
        "INTERRUPTED",
    ):
        raise ValueError("Invalid attempts must be rerun from their original template")
    chosen = agent or meta["agent"]
    validate_world(chosen, meta["world_id"])
    if chosen != meta["agent"] or type(additional_s) is not int or additional_s < 1:
        raise ValueError("Keep the same adapter and specify a positive additional budget")
    return dict(
        agent=chosen,
        world_id=meta["world_id"],
        target=meta["target"],
        budget_s=additional_s,
        trial_id=meta["trial_id"],
        checkpoint=cp,
        checkpoint_sha=fingerprint,
    )


class Trial:
    def __init__(
        self,
        base,
        *,
        agent,
        target,
        world_id,
        budget_s,
        slot=0,
        cpu_pair=None,
        trial_id=None,
        checkpoint=None,
        checkpoint_sha=None,
        config=None,
        preflight_path=None,
        cancel=None,
        attempt=1,
        acceptance=False,
        primary_sha256=None,
        expected_model=None,
        backend="docker",
    ):
        if backend not in ("docker", "native"):
            raise ValueError("Unknown execution backend")
        if backend == "native" and slot != 0:
            raise ValueError("Native supports slot 1 only")
        self.backend, self.native = backend, None
        self.base = Path(base).resolve()
        self.agent = agent
        self.target = target
        self.prompt = target_prompt(target)
        validate_world(agent, world_id)
        self.world_id = world_id
        self.slot = slot
        self.cpu_pair = cpu_pair
        self.budget = budget_s
        self.trial = trial_id or secrets.token_hex(8)
        if (acceptance or primary_sha256 is not None) and (agent == "smoke" or checkpoint):
            raise ValueError("A batch entry requires a fresh model trial")
        if primary_sha256 is not None:
            if world_id not in WORLDS:
                raise ValueError("Primary trials require a frozen world")
            if acceptance or not re.fullmatch(r"[0-9a-f]{64}", primary_sha256):
                raise ValueError("Invalid primary plan fingerprint")
            group, prefix = "primary", "ev_"
        elif agent == "smoke":
            group, prefix = "engineering", "dev_"
        elif checkpoint:
            group, prefix = "continuation", "ev_"
        else:
            group, prefix = "acceptance", "qa_"
        self.id = prefix + secrets.token_hex(7)
        self.root = self.base / "runs" / self.id
        self.stage = self.base / "stage" / self.id
        self.logs = self.root / "driver"
        self.tel = self.root / "world_state" / "telemetry"
        self.cp = checkpoint
        self.cp_sha = checkpoint_sha
        self.offset = 0
        self.config = config or {}
        self.active_check = preflight_path
        self.cancel = cancel or threading.Event()
        self.status = dict(
            attempt_id=self.id,
            attempt=attempt,
            trial_id=self.trial,
            target=target,
            agent=agent,
            world_id=world_id,
            slot=slot,
            budget_s=budget_s,
            phase="PREPARING",
            group=group,
            primary_sha256=primary_sha256,
            included=False,
        )
        if backend == "native":
            self.status["backend"] = backend
        if expected_model is not None:
            self.status["expected_model"] = expected_model
        self.adapter = self.j = self.clock = self.mon = self.rec = self.trace = self.bridge = None
        self.env_started = False
        self.stop_reason = STOP_MANUAL
        self.trigger = "INVALID_ENV"
        self.end_ns = None
        self.failures = []
        self.smoke_value = None
        self.interrupt_reason = self.interrupt_detail = None
        self.child_rc = None
        self.tokens = TokenMeter(agent)

    def update(self, **changes):
        self.status.update(changes, updated_at=stamp())
        self.status["tokens"] = self.tokens.summary()
        atomic(self.root / "status.json", self.status)

    def prepare(self):
        template = local_template
        if self.backend == "native":
            from .backends import native

            self.native = native.NativeBackend(self)
            native.make_run_dir(self.root)
            native.make_run_dir(self.stage)
            template = native.local_template
        else:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=False)
            self.stage.mkdir(mode=0o755, parents=True, exist_ok=False)
            self.stage.chmod(0o755)
        self.logs.mkdir(mode=0o700)
        self.update()
        env = environment(
            self.base,
            self.agent,
            self.config,
            self.slot,
            self.budget,
            self.active_check,
            self.cpu_pair,
            backend=self.backend,
        )
        self.resume = None
        if self.cp:
            if not self.cp_sha:
                raise ValueError("Missing parent digest")
            manifest = restore_checkpoint(self.cp, self.root, mode="fresh", expected_sha256=self.cp_sha)
            m = manifest["metadata"]
            if (m["trial_id"], m["world_id"], m["target"]) != (self.trial, self.world_id, self.target):
                raise ValueError("Parent task mismatch")
            if self.target in manifest["baseline"]["completed_ids"] or m["outcome"].startswith(
                "INVALID"
            ):
                raise ValueError("Ineligible parent")
            self.offset = m["elapsed_ms"]
            self.resume = self.root / "resume"
            self.seed = self.resume / "world"
            self.status.update(parent=m["attempt_id"], parent_sha256=self.cp_sha, resume_mode="fresh")
        elif self.agent == "smoke":
            self.seed = template(self.base)
        elif self.world_id in WORLDS:
            w = validate_templates(self.base)[self.world_id]
            self.seed = self.base / "eval_worlds_v1/frozen/templates" / self.world_id
            self.status.update(freeze_sha256=FREEZE, world_sha256=w["tree_sha256"])
        else:
            self.seed = template(self.base, custom_seed(self.world_id))
            self.status.update(world_sha256=read(self.seed / MARKER)["sha256"])
        if not (self.seed / "level.dat").is_file():
            raise ValueError("Missing world")
        if self.native:
            self.adapter = self.native.adapter()
        else:
            self.adapter = adapters.create_adapter(
                self.agent, config=self.config, stage=self.stage, logs=self.logs
            )
        self.adapter.prepare()
        if self.status.get("expected_model", self.adapter.model) != self.adapter.model:
            raise ValueError("Adapter model differs from the experiment manifest")
        if self.cp:
            if m["agent"] != self.agent or m["model"] != self.adapter.model:
                raise ValueError("Adapter or model change on continuation")
        self.status.update(model=self.adapter.model, offset_ms=self.offset)
        self.recording = env.pop("recording")
        atomic(
            self.logs / "protocol.json",
            dict(
                **self.status,
                prompt=self.prompt,
                environment=env,
                mc_version="26.4.1",
                recording=self.recording,
            ),
        )
        self.update(phase="BOOTING")

    def _ready(self):
        tel = self.tel
        # No movement or test messages in a measured world.
        if not (tel / "judge.sock").is_socket():
            raise RuntimeError("Judge unavailable")
        validate_play_world(self.base, self.root / "world_state/dedicated_server/world", self.world_id)
        if not self.native:
            self.cgroup, self.sandbox_pid = sandbox_scope("gethere-agent-" + self.id)

    def _start_docker(self):
        env = read(self.logs / "protocol.json")["environment"]
        return start_run(
            self.id,
            self.base,
            "26.4.1",
            self.seed,
            world_cpus=env["world_cpus"],
            agent_cpus=env["agent_cpus"],
            world_mem="8g",
            agent_mem="4g",
            budget_s=self.budget,
            target_advancements=self.target,
            server_mode="dedicated",
            render_mode="gpu",
            allow_f3=True,
            wait_ready=True,
            world_image=env["images"]["world"],
            agent_image=env["images"]["agent"],
            resume_dir=self.resume,
            on_ready=self._ready,
        )

    def boot(self):
        self.env_started = True
        if self.native:
            meta = self.native.start(on_ready=self._ready)
            sandbox = self.native.sandbox
            containers = []
            workspace = sandbox.workspace
            scope = {"sandbox_tmp": sandbox.tmp, "pids": self.native.pids}
            console = {"command": sandbox.command, "owner": self.native.cli_uid}
        else:
            meta = self._start_docker()
            containers = [meta["world_container"], meta["agent_container"]]
            workspace = self.root / "agent_workspace"
            scope = {"cgroup": self.cgroup, "sandbox_pid": self.sandbox_pid}
            console = {}
        clk = self.clock = MatchClock(meta["clock_shm"], writable=True)
        s = clk.read()
        self.zero = s["start_mono_ns"]
        self.deadline = s["deadline_mono_ns"]
        self.j = Journal(self.logs / "events.jsonl", self.zero, self.offset)
        self.rec = Recorder(
            self.root / "ipc",
            self.root / "recording",
            self.zero,
            offset_ms=self.offset,
            codec=self.recording["codec"],
        )
        self.rec.start()
        self.mon = Monitor(self.root, self.j, self.rec, containers)
        self.mon.start()
        self.trace = Workspace(workspace, self.logs, self.j, **scope)
        self.trace.start()
        self.bridge = Bridge(
            self.stage / "io.sock",
            meta.get("agent_container"),
            self.deadline,
            self.logs / "console.jsonl",
            self.j,
            **console,
        )
        self.j.emit(
            "anchor",
            ns=self.zero,
            start_utc_ns=s["start_utc_ns"],
            offset_ms=self.offset,
            attempt_id=self.id,
            trial_id=self.trial,
            deadline_ns=self.deadline,
        )
        self.update(phase="RUNNING", start_utc_ns=s["start_utc_ns"], start_ns=self.zero)
        if not self.cancel.is_set() and not self.mon.invalid:
            self.adapter.start(prompt=self.prompt, deadline_ns=self.deadline, budget_s=self.budget)

    def events(self):
        for e in self.adapter.events():
            event = dict(e)
            kind = event.pop("kind")
            ns = event.pop("host_mono_ns", None) or mono_ns()
            self.j.emit("adapter." + kind, ns=ns, data=event)
            in_budget = self.zero <= ns < min(self.deadline, self.end_ns or self.deadline)
            if in_budget and (sample := self.tokens.observe(kind, event)):
                self.j.emit("token_usage", ns=ns, **sample)
            if kind == "smoke_result":
                self.smoke_value = event["value"]
            if kind == "exit":
                self.child_rc = event.get("rc")
            if kind == "turn" and event.get("state") == "final" and event.get("stop_reason"):
                self.status["cli_stop_reason"] = event["stop_reason"]
            if kind in STATUS_ERRORS and in_budget and not self.interrupt_reason:
                self.interrupt_reason = STATUS_ERRORS[kind]
                self.interrupt_detail = event.get("reason")

    def supervise(self):
        last = 0
        while True:
            self.events()
            now = mono_ns()
            if self.interrupt_reason:
                self.trigger = self.interrupt_reason
                break
            if self.cancel.is_set():
                self.trigger = "CANCELLED"
                break
            if self.native and self.native.world.proc.poll() is not None:
                self.mon.invalid = "world_exited"
            if self.mon.invalid:
                self.trigger = "INVALID_ENV"
                break
            if (self.tel / "integrity_violations.jsonl").exists() and (
                self.tel / "integrity_violations.jsonl"
            ).stat().st_size:
                self.trigger = "INVALID_PROTOCOL"
                break
            if (self.tel / "target_reached.json").is_file():
                self.trigger = "TARGET"
                self.stop_reason = STOP_TARGET_REACHED
                break
            if now >= self.deadline:
                self.trigger = "TIMEOUT"
                self.stop_reason = STOP_TIMEOUT
                break
            rc = self.adapter.poll()
            if rc is not None:
                self.events()
                # Docker can fail independently of the CLI. Require the wrapper's
                # own exit event and completed tool discovery before isolating it.
                if self.interrupt_reason:
                    self.trigger = self.interrupt_reason
                elif rc == 0:
                    self.trigger = "AGENT_FAILED"
                elif (
                    0 < rc < 125 and self.child_rc == rc and getattr(self.adapter, "tools_ready", False)
                ):
                    self.trigger = "INVALID_CLI"
                else:
                    self.trigger = "INVALID_ENV"
                self.status["cli_rc"] = rc
                break
            if now - last >= 2_000_000_000:
                self.update(
                    remaining_s=round((self.deadline - now) / 1e9, 2),
                    calls=self.bridge.calls,
                    images=self.bridge.pictures,
                    recording=self.rec.status(),
                    health_samples=self.mon.samples,
                )
                last = now
            self.cancel.wait(min(0.06, max(0, (self.deadline - mono_ns()) / 1e9)))

    def _safe(self, name, fn):
        try:
            return fn()
        except Exception as exc:
            self.failures.append(name + ":" + type(exc).__name__)
            with (self.logs / "errors.log").open("a") as f:
                traceback.print_exc(file=f)
            return None

    def finish(self):
        if self.clock:
            snap = self._safe("freeze", lambda: self.clock.freeze_timeout(self.stop_reason))
            if snap:
                self.end_ns = snap["end_mono_ns"]
            else:
                self.trigger = "INVALID_ENV"
                self.end_ns = mono_ns()
            self._safe("clock_close", self.clock.close)
        if self.bridge:
            self.bridge.closed = True
        # Signal recorder immediately. Flush in parallel with stopping the game so
        # encoding never advances the saved world or delays the input cutoff.
        rec_status = {}

        def recorder_stop():
            result = self._safe("recording", lambda: self.rec.stop(end_ns=self.end_ns))
            if result:
                rec_status.update(result)

        def native_console_stop():
            # Close the launcher before reaping offline descendants. Keep the
            # workspace in place for the final trace scan while the game saves.
            self._safe("bridge_close", self.bridge.close)
            self.native.sandbox.stop()

        jobs = []
        if self.mon:
            self.mon.done.set()
        if self.trace:
            self.trace.done.set()
        for obj, name, fn in [
            (self.rec, "recorder_stop", recorder_stop),
            (self.adapter, "adapter_stop", lambda: self.adapter.stop()),
            (self.bridge if self.native else None, "sandbox_stop", native_console_stop),
        ]:
            if obj:
                t = threading.Thread(target=self._safe, args=(name, fn))
                t.start()
                jobs.append(t)
        if self.env_started:
            if self.native:
                self._safe("world_stop", lambda: self.native.world.close(self.stop_reason))
            else:
                self._safe("world_stop", lambda: stop_run(self.id, self.base, self.stop_reason))
        for t in jobs:
            t.join()
        if self.adapter:
            self._safe("adapter_close", self.adapter.close)
            # The CLI stdout reader may deliver a service error just before EOF.
            if self.j:
                self._safe("drain", self.events)
        if self.bridge and not self.native:
            self._safe("bridge_close", self.bridge.close)
        if self.trace:
            self.status["trace"] = self._safe("trace", self.trace.stop)
        if self.native:
            self._safe("native_close", self.native.close)
        if self.mon:
            self.status["health"] = self._safe("health", self.mon.stop)
        if self.rec:
            self.status["recording"] = rec_status
        self._safe("stage", lambda: shutil.rmtree(self.stage, ignore_errors=True))
        report_path = self.tel / "judge_summary.json"
        report = (
            (self._safe("judge_read", lambda: read(report_path)) or {}) if report_path.exists() else {}
        )
        result = verdict(self.interrupt_reason or self.trigger, report)
        if self.native and self.failures:
            result = "INVALID_ENV"
        if result in ("INVALID_CLI", "INVALID_SERVICE"):
            reason = (
                self.status.get("cli_stop_reason") if result == "INVALID_CLI" else self.interrupt_detail
            )
        else:
            reason = self.interrupt_detail if result == self.interrupt_reason else None
        if result in SCORED | INTERRUPTIONS and (
            not self.mon or self.mon.invalid or not self.status.get("health")
        ):
            result = "INVALID_ENV"
        if result == "INVALID_ENV" and self.mon and self.mon.invalid:
            reason = self.mon.invalid
        if self.agent == "smoke" and self.smoke_value is None:
            result = "INVALID_ENV"
        # Only the closed bridge counts. Adapter events describe intent, not execution.
        if result in ("TIMEOUT", "AGENT_FAILED") and not (self.bridge and self.bridge.calls):
            if getattr(self.adapter, "tools_ready", None) is False:
                result, reason = "INVALID_ENV", "gethere_mcp_unavailable"
            elif result == "AGENT_FAILED" and self.agent != "smoke":
                result = "REVIEW_REQUIRED" if self.bridge else "INVALID_ENV"
        self.status.update(
            **outcome(result, reason),
            wall_ms=report.get("wall_ms", 0),
            elapsed_ms=self.offset + report.get("wall_ms", 0),
            stop_trigger=self.trigger,
            verified=report.get("verified_target_reached", False),
            failures=self.failures,
            smoke_value=self.smoke_value,
            included=self.status["group"] == "primary" and result in SCORED,
        )
        if self.j:
            self.j.emit("trial_end", ns=self.end_ns, outcome=result)
            self.j.close()
            self.status["streams"] = self._safe(
                "timeline", lambda: timeline(self.root, self.zero, self.offset)
            )
        if report.get("finalized") and report.get("integrity_ok") and not (
            self.native and self.failures
        ):
            fields = (
                "elapsed_ms",
                "target",
                "agent",
                "model",
                "world_id",
                "trial_id",
                "attempt_id",
                "phase",
                "group",
            )
            meta = {k: self.status[k] for k in fields}
            meta["outcome"] = meta.pop("phase")
            meta["native_session"] = False
            dest = self.root / "checkpoint"
            saved = self._safe("checkpoint", lambda: create_checkpoint(self.root, dest, metadata=meta))
            if saved:
                self.status["checkpoint_sha256"] = digest(dest / "manifest.json")
        self.status.pop("remaining_s", None)
        self.status["recording_complete"] = recording_complete(rec_status)
        self.status["analysis_eligible"] = bool(
            self.status["included"]
            and self.status["recording_complete"]
            and not self.failures
            and self.status.get("trace", {}).get("gaps") == 0
            and not self.status.get("streams", {}).get("malformed")
            and not self.status.get("health", {}).get("recording_issues")
        )
        if self.j:
            self.status.update(
                end_ns=self.end_ns,
                calls=self.bridge.calls if self.bridge else 0,
                images=self.bridge.pictures if self.bridge else 0,
                health_samples=self.mon.samples if self.mon else 0,
            )
        self.update()
        self._safe("archive", self.seal)
        if self.failures and self.failures[-1].startswith("archive:"):
            self.update(analysis_eligible=False)
        return self.status

    def seal(self):
        files = [
            self.root / "status.json",
            self.root / "run_meta.json",
            self.root / "checkpoint/manifest.json",
        ]
        for sub in (self.logs, self.tel, self.root / "recording"):
            files.extend(sub.rglob("*"))
        hashes = {
            str(f.relative_to(self.root)): digest(f)
            for f in files
            if f.is_file() and not f.is_symlink()
        }
        atomic(self.logs / "evidence.json", dict(attempt_id=self.id, sha256=hashes))

    def run(self):
        try:
            self.prepare()
            self.boot()
            self.supervise()
        except Exception as exc:
            if not self.logs.is_dir():
                raise
            with (self.logs / "errors.log").open("a") as f:
                traceback.print_exc(file=f)
            self.failures.append("trial:" + type(exc).__name__)
            self.trigger = "INVALID_ENV"
        return self.finish()
