"""Operator interface. Planning and verification never start the game or an agent."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib
import json
import os
import re
import shutil
import signal
import threading
import time
from pathlib import Path

from . import adapters
from .checkpoints import create_checkpoint, verify_checkpoint
from .evidence import digest, inspect_time
from .orchestrator import DEFAULT_BASE
from .recording import RECORDING_BYTES_PER_SECOND
from .runtime import (
    CANDIDATES,
    MAX_SLOTS,
    WORLDS,
    Trial,
    plan,
    preflight,
    read,
    recording_space,
    resume_spec,
    slots_locked,
    target_prompt,
    validate_templates,
)
from .scheduler import batch, dispatch_info, remaining
from .seed_manager import parse_seed
from .usage import replay

SLOT_COUNTS = range(1, MAX_SLOTS + 1)


def budget(s):
    m = re.fullmatch(r"([1-9][0-9]*)([smh]?)", s)
    if not m:
        raise argparse.ArgumentTypeError("Use seconds or an integer followed by s, m or h")
    return int(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[m[2]]


def cutoff(s):
    try:
        value = dt.datetime.fromisoformat(s)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use an ISO 8601 timestamp with UTC offset") from exc
    if value.tzinfo is None:
        raise argparse.ArgumentTypeError("The start cutoff requires an explicit UTC offset")
    return value


def parser():
    p = argparse.ArgumentParser(prog="python3 -m gethere")
    p.add_argument("--base", type=Path, help="Override the selected backend's data directory")
    p.add_argument(
        "--backend",
        choices=("docker", "native"),
        help="Docker by default. Linux Native uses a single worker per instance.",
    )
    p.add_argument(
        "--plugin", action="append", default=[], help="Trusted module registering an adapter"
    )
    p.add_argument("--settings", type=Path, help="Operator JSON with non-secret per-adapter options")
    cmds = p.add_subparsers(dest="action", required=True)
    for action in (
        "check",
        "preflight",
        "plan",
        "batch",
        "smoke",
        "run",
        "resume",
        "checkpoint",
        "verify",
        "inspect",
        "usage",
    ):
        c = cmds.add_parser(action)
        if action in ("check", "preflight", "run", "resume", "smoke", "plan", "batch"):
            c.add_argument("--backend", dest="local_backend", choices=("docker", "native"))
        if action in ("batch", "plan"):
            c.add_argument("--config", type=Path, default=CANDIDATES)
            c.add_argument("--agents", nargs="+", help="Adapter list for the task manifest")
            c.add_argument(
                "--workers",
                nargs="+",
                metavar="AGENT",
                help="Assign one adapter per slot. Repeated names share a queue.",
            )
            c.add_argument(
                "--start-before",
                type=cutoff,
                help="Dispatch attempts before this ISO 8601 time with UTC offset",
            )
        if action == "plan":
            c.add_argument("--out", type=Path)
        if action == "batch":
            c.add_argument("--retries", type=int, choices=range(3), default=2)
            c.add_argument(
                "--continue-batch", metavar="BATCH", help="Requeue only unresolved primary trials"
            )
        if action in ("batch", "preflight"):
            c.add_argument(
                "--jobs",
                type=int,
                choices=SLOT_COUNTS,
                default=1 if action == "preflight" else None,
            )
        if action in ("batch", "run", "resume"):
            c.add_argument(
                "--execute", action="store_true", help="Run the specified workload (default preview)"
            )
        if action in ("run", "resume", "smoke"):
            c.add_argument("--slot", type=int, choices=SLOT_COUNTS, default=1)
        if action == "run":
            c.set_defaults(retries=0, start_before=None, continue_batch=None, workers=None)
            c.add_argument("--agent", required=True)
            source = c.add_mutually_exclusive_group(required=True)
            source.add_argument("--world", choices=sorted(WORLDS), help="Frozen Eval Worlds v1 save")
            source.add_argument(
                "--seed",
                type=parse_seed,
                metavar="INT64",
                help="Generate a local survival world from a signed 64-bit integer",
            )
            source.add_argument("--seeds", type=Path, help="JSON list of signed 64-bit seeds")
            c.add_argument("--parallel", type=int, choices=SLOT_COUNTS, default=1)
            c.add_argument("--target", required=True)
            c.add_argument("--budget", type=budget, default=10800)
        if action == "resume":
            c.add_argument("--from", type=Path, required=True, dest="source")
            c.add_argument("--additional-budget", type=budget, required=True)
            c.add_argument("--mode", choices=("fresh",), default="fresh")
        if action == "smoke":
            c.add_argument("--budget", type=budget, default=10)
            c.add_argument("--with-resume", action="store_true")
        if action == "checkpoint":
            c.add_argument("run_dir", type=Path)
            c.add_argument("destination", type=Path)
        if action == "inspect":
            c.add_argument("--at-ms", type=int, required=True, help="Cumulative match time")
        if action in ("verify", "inspect"):
            c.add_argument("directory", type=Path)
        if action == "usage":
            c.add_argument("directories", type=Path, nargs="+")
    return p


def show(obj):
    print(json.dumps(obj, ensure_ascii=False, default=str), flush=True)


def verify_run(root):
    if (root / "manifest.json").is_file():
        return {"verified_files": verify_checkpoint(root)["file_count"]}
    record = read(root / "driver/evidence.json")
    for rel, h in record["sha256"].items():
        f = root / rel
        if not f.resolve().is_relative_to(root.resolve()) or f.is_symlink() or digest(f) != h:
            raise ValueError("Evidence mismatch: " + rel)
    status = read(root / "status.json")
    if status.get("checkpoint_sha256"):
        verify_checkpoint(root / "checkpoint", expected_sha256=status["checkpoint_sha256"])
    return {"verified_files": len(record["sha256"]), "phase": status["phase"]}


def seed_worlds(path):
    seeds = read(path)
    if not isinstance(seeds, list) or not seeds or not all(type(n) in (str, int) for n in seeds):
        raise ValueError("Expected a nonempty JSON list of seeds")
    worlds = [f"seed:{parse_seed(str(n))}" for n in seeds]
    if len(worlds) != len(set(worlds)):
        raise ValueError("Duplicate seed")
    return worlds


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if selected := getattr(args, "local_backend", None):
        if args.backend and args.backend != selected:
            cli.error("Conflicting backend selections")
        args.backend = selected
    args.backend = args.backend or "docker"
    native = None
    if args.backend == "native":
        from .backends import native

        if any((getattr(args, k, None) or 1) != 1 for k in ("slot", "jobs", "parallel")):
            cli.error("Linux Native permits only one slot per instance")
    for mod in args.plugin:
        importlib.import_module(mod)
    base = (args.base or (native.DEFAULT_BASE if native else DEFAULT_BASE)).resolve()
    settings = read(args.settings) if args.settings else {}
    op = args.action
    if op == "usage":
        for directory in args.directories:
            show(replay(directory))
        return
    if op == "inspect":
        show(inspect_time(args.directory, args.at_ms))
        return
    if op == "verify":
        show(verify_run(args.directory))
        return
    if op == "checkpoint":
        c = create_checkpoint(args.run_dir, args.destination, metadata={})
        show(
            {
                "files": c["file_count"],
                "metadata": c["metadata"],
                "sha256": digest(args.destination / "manifest.json"),
            }
        )
        return
    if op == "check":
        if native:
            inventory = native.check(base, settings)
            if (base / "eval_worlds_v1").exists():
                inventory["worlds"] = list(validate_templates(base))
            show(inventory)
            return
        configured = [k for k in settings if k in adapters.DEFAULT_MODELS] or adapters.DEFAULT_AGENTS
        show(
            {
                "worlds": list(validate_templates(base)),
                "agents": {
                    k: adapters.preflight(k, settings.get(k, {})) for k in configured
                },
                "plan_cells": len(plan(agents=configured)),
            }
        )
        return
    if op in ("batch", "plan"):
        raw = args.config.read_bytes()
        manifest = json.loads(raw)
        specs = plan(agents=args.agents, raw=raw)
        schedule = manifest.get("schedule", "shared")
        if args.workers:
            specs = [s for s in specs if s["agent"] in args.workers]
        if op == "batch":
            args.jobs = args.jobs or (len(args.workers) if args.workers else 1)
        dispatch = dispatch_info(
            specs,
            schedule,
            args.start_before,
            getattr(args, "jobs", None),
            args.workers,
            backend=args.backend,
        )
    elif op == "run":
        if args.agent == "smoke":
            raise ValueError("Use the smoke subcommand with DEV42")
        if args.seeds:
            if args.slot != 1:
                raise ValueError("Seed lists use the queue starting at slot 1")
            worlds = seed_worlds(args.seeds)
            op, schedule = "batch", "shared"
            args.jobs = args.parallel
        else:
            if args.parallel != 1:
                raise ValueError("--parallel requires --seeds")
            worlds = [args.world or f"seed:{args.seed}"]
        specs = [
            dict(
                agent=args.agent, target=args.target, world_id=w, budget_s=args.budget, acceptance=True
            )
            for w in worlds
        ]
        if args.seeds:
            dispatch = dispatch_info(specs, schedule, None, args.jobs, backend=args.backend)
    elif op == "resume":
        cp = args.source if (args.source / "manifest.json").is_file() else args.source / "checkpoint"
        specs = [resume_spec(cp, args.additional_budget, args.mode)]
    elif op == "smoke":
        specs = [
            dict(
                agent="smoke",
                target="minecraft:story/smelt_iron",
                world_id="DEV42",
                budget_s=args.budget,
            )
        ]
    else:
        specs = []
    if args.action in ("run", "resume", "smoke"):
        target_prompt(specs[0]["target"])
    if native:
        unsupported = {s["agent"] for s in specs} - native.BINARIES.keys() - {"smoke"}
        if unsupported:
            cli.error(f"Unsupported Native adapters: {sorted(unsupported)}")
    if op == "plan":
        seconds = sum(s["budget_s"] for s in specs)
        if args.out:
            with args.out.open("x") as f:
                json.dump(specs, f, indent=2)
        show(
            {
                "count": len(specs),
                "group": "primary" if specs[0].get("primary_sha256") else "acceptance",
                "hours_max": seconds / 3600,
                "recording_bytes_estimate": seconds * RECORDING_BYTES_PER_SECOND,
                "started": 0,
                **dispatch,
            }
        )
        return
    if op in ("run", "batch", "resume") and not args.execute:
        info = dispatch if op == "batch" else {}
        if native and op != "batch":
            info = {"backend": "native", "included": False}
        if op == "batch" and args.continue_batch:
            pending, history = remaining(base, args.continue_batch, specs, args.retries, dispatch)
            first = {}
            for t in pending:
                n = history["attempts_before"].get(t["trial_id"], 0) + 1
                first.setdefault(t["agent"], dict(t, attempt=n))
            show(
                dict(
                    preview=True, count=len(pending), first_by_agent=first, started=0, **history, **info
                )
            )
            return
        show({"preview": True, "count": len(specs), "first": specs[0], "started": 0, **info})
        return
    if op == "batch" and args.start_before and time.time() >= args.start_before.timestamp():
        show({"started": 0, "reason": "start_before", **dispatch})
        return
    if os.geteuid() != 0:
        raise PermissionError("Use the root operator account for execution")
    cancel = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: cancel.set())
    slots = list(range(args.jobs)) if hasattr(args, "jobs") else [args.slot - 1]
    lease = native.instance(base) if native else contextlib.nullcontext()
    with lease, slots_locked(base, slots, settings.get("cpu")) as pairs:
        if op == "batch" and args.continue_batch:
            pending, history = remaining(base, args.continue_batch, specs, args.retries, dispatch)
            if not pending:
                reason = "retry_budget" if history["exhausted_trials"] else "complete"
                show({"started": 0, "reason": reason, **history})
                return
        live = [x for x in specs if x["agent"] != "smoke"]
        if live:
            if any(s["world_id"] in WORLDS for s in live):
                validate_templates(base)

            required = recording_space(max(t["budget_s"] for t in live), len(slots))
            if shutil.disk_usage(base).free < required:
                raise OSError("Insufficient recording space for requested concurrency")
            check_adapter = native.check_adapter if native else adapters.preflight
            for name, expected in {s["agent"]: s.get("expected_model") for s in live}.items():
                info = check_adapter(name, settings.get(name, {}))
                if info.get("ok") is False:
                    raise RuntimeError(f"{name} failed readiness check")
                if expected and info.get("model") != expected:
                    raise ValueError(f"{name} model differs from the experiment manifest")
        check = None
        if live or op == "preflight":
            if native:
                from .backends.preflight import preflight as native_preflight

                check = native_preflight(base, pairs[0], cancel)
            else:
                check = preflight(base, slots, pairs)
        if op == "preflight" or cancel.is_set():
            show({"preflight": check, "started": 0})
            return
        if op == "batch":
            summary = batch(
                base,
                specs,
                check,
                cancel,
                settings,
                args.retries,
                cpu_pairs=pairs,
                schedule=schedule,
                start_before=args.start_before,
                continuation=args.continue_batch,
                workers=args.workers,
                report=show,
                backend=args.backend,
            )
            show(summary)
            if summary["review_needed"]:
                raise SystemExit(1)
            return
        for index in range(2 if op == "smoke" and args.with_resume else 1):
            spec = specs[0]
            t = Trial(
                base,
                **spec,
                backend=args.backend,
                config=settings.get(spec["agent"], {}),
                slot=slots[0],
                cpu_pair=pairs[slots[0]],
                preflight_path=check,
                cancel=cancel,
            )
            result = t.run()
            show(result)
            if result["phase"].startswith("INVALID") or result["review_needed"] or result["failures"]:
                raise SystemExit(1)
            if op == "smoke":
                if (
                    result["phase"] != "TIMEOUT"
                    or not result["recording"].get("segments")
                    or result["smoke_value"] != index + 1
                ):
                    raise RuntimeError("Engineering check failed")
                verify_run(t.root)
                specs = [resume_spec(t.root / "checkpoint", args.budget)]
            if cancel.is_set():
                return


if __name__ == "__main__":
    main()
