"""Operator interface. Planning and verification never start the game or an agent."""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import queue
import re
import secrets
import shutil
import signal
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import adapters
from .checkpoints import create_checkpoint, verify_checkpoint
from .evidence import atomic, digest, inspect_time
from .health import DEFAULTS
from .orchestrator import DEFAULT_BASE
from .recording import RECORDING_BYTES_PER_SECOND
from .usage import replay
from .runtime import (
    CANDIDATES,
    MAX_SLOTS,
    WORLDS,
    Trial,
    plan,
    preflight,
    read,
    resume_spec,
    slots_locked,
    stamp,
    target_prompt,
    validate_templates,
)
from .seed_manager import parse_seed

RETRYABLE = {"INVALID_SERVICE", "INVALID_CLI"}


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
    p.add_argument("--base", type=Path, default=DEFAULT_BASE)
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
        if action in ("batch", "plan"):
            c.add_argument("--config", type=Path, default=CANDIDATES)
            c.add_argument("--agents", nargs="+", default=["codex", "dsh", "agy"])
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
            c.add_argument("--jobs", type=int, choices=range(1, MAX_SLOTS + 1), default=1)
        if action in ("batch", "run", "resume"):
            c.add_argument(
                "--execute", action="store_true", help="Run the specified workload (default preview)"
            )
        if action in ("run", "resume", "smoke"):
            c.add_argument("--slot", type=int, choices=range(1, MAX_SLOTS + 1), default=1)
        if action == "run":
            c.add_argument("--agent", required=True)
            source = c.add_mutually_exclusive_group(required=True)
            source.add_argument("--world", choices=sorted(WORLDS), help="Frozen Eval Worlds v1 save")
            source.add_argument(
                "--seed",
                type=parse_seed,
                metavar="INT64",
                help="Generate a local survival world from a signed 64-bit integer",
            )
            c.add_argument("--target", required=True)
            c.add_argument("--budget", type=budget, default=10800)
        if action == "resume":
            c.add_argument("--from", type=Path, required=True, dest="source")
            c.add_argument("--additional-budget", type=budget, required=True)
            c.add_argument("--mode", choices=("fresh", "full"), required=True)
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


def dispatch_info(specs, schedule, start_before, jobs=None):
    if schedule not in ("shared", "per_agent"):
        raise ValueError("Unknown schedule")
    lanes = list(dict.fromkeys(t["agent"] for t in specs)) if schedule == "per_agent" else []
    if lanes and jobs is not None and jobs != len(lanes):
        raise ValueError("The per_agent schedule needs exactly one job per agent")
    return {
        "schedule": schedule,
        "slot_agents": lanes,
        "start_before": start_before.isoformat() if start_before else None,
    }


def remaining(base, name, specs, retries, dispatch):
    """Read a closed batch without changing its ledger or renewing any trial's retry budget."""
    if not re.fullmatch(r"batch_[0-9a-f]{14}", name) or dispatch["schedule"] != "per_agent":
        raise ValueError("Expected a primary per-agent batch ID")
    parent = base / name
    old = read(parent / "plan.json")
    summary = read(parent / "summary.json")
    if summary["batch"] != name or summary["review_needed"]:
        raise ValueError("Batch not cleared for continuation")
    if old["slot_agents"] != dispatch["slot_agents"] or old["retries"] != retries:
        raise ValueError("Keep the original slots and retry limit")
    for path in base.glob("batch_*/plan.json"):
        if read(path).get("continued_from") == name:
            raise ValueError(f"Already continued by {path.parent.name}")

    # A child plan is an ordered subset of the same frozen manifest.
    manifest = iter(specs)
    pending = {}
    for task in old["trials"]:
        key = task["trial_id"]
        spec = {k: v for k, v in task.items() if k != "trial_id"}
        if key in pending or not spec.get("primary_sha256") or spec not in manifest:
            raise ValueError("Batch differs from the frozen manifest")
        pending[key] = task
    counts = dict(old.get("attempts_before", {}))
    active = {}
    ledger = parent / "attempts.jsonl"
    for line in ledger.read_text().splitlines():
        row = json.loads(line)
        if row["phase"] == "DEFERRED":
            continue
        key, aid = row["trial_id"], row["attempt_id"]
        task = pending[key]
        if row["phase"] == "PREPARE":
            if key in active or row["attempt"] != counts.get(key, 0) + 1:
                raise ValueError("Non-sequential attempt")
            active[key] = aid
            continue
        if active.pop(key, None) != aid or not re.fullmatch(r"ev_[0-9a-f]{14}", aid):
            raise ValueError("Unmatched attempt")
        run = base / "runs" / aid
        status = read(run / "status.json")
        expected = dict(task, attempt_id=aid, attempt=counts.get(key, 0) + 1, group="primary")
        expected.update(phase=row["phase"], included=row["included"])
        if (
            not expected.items() <= status.items()
            or row["attempt"] != expected["attempt"]
            or digest(run / "status.json")
            != read(run / "driver/evidence.json")["sha256"]["status.json"]
        ):
            raise ValueError(f"Attempt record mismatch: {aid}")
        if status["included"]:
            del pending[key]
            counts.pop(key, None)
        elif status["phase"] in RETRYABLE | {"INVALID_ENV", "CANCELLED"}:
            counts[key] = status["attempt"]
        else:
            raise ValueError(f"Review required: {aid}")
    if active:
        raise ValueError("Unfinished attempt")
    return list(pending.values()), {
        "continued_from": name,
        "attempts_before": counts,
        "parent_plan_sha256": digest(parent / "plan.json"),
        "parent_attempts_sha256": digest(ledger),
        "exhausted_agents": sorted(
            {t["agent"] for key, t in pending.items() if counts.get(key, 0) > retries}
        ),
    }


def batch(
    base,
    specs,
    checks,
    cancel,
    settings,
    retries,
    *,
    cpu_pairs,
    schedule="shared",
    start_before=None,
    continuation=None,
):
    jobs = len(read(checks)["slots"])
    dispatch = dispatch_info(specs, schedule, start_before, jobs)
    lanes = dispatch["slot_agents"]
    if continuation:
        table, history = remaining(base, continuation, specs, retries, dispatch)
        if not table:
            return {"started": 0, "review_needed": False, "reason": "complete"}
    else:
        table = [dict(**s, trial_id=secrets.token_hex(8)) for s in specs]
        history = {}
    previous = history.get("attempts_before", {})
    deadline = start_before.timestamp() if start_before else None
    prefix = "batch_" if all(t.get("primary_sha256") for t in specs) else "qa_batch_"
    root = base / (prefix + secrets.token_hex(7))
    root.mkdir(mode=0o700)
    queues = {name: queue.Queue() for name in lanes or [None]}
    started = set()
    failures = {}
    blocked = set(history.get("exhausted_agents", ()))
    reviews = []
    halt = threading.Event()
    cutoff_reached = threading.Event()
    lock = threading.Lock()
    atomic(
        root / "plan.json",
        dict(
            created=stamp(),
            trials=table,
            preflight=checks.name,
            preflight_sha256=digest(checks),
            retries=retries,
            **history,
            **dispatch,
        ),
    )
    for task in table:
        queues[task["agent"] if lanes else None].put(task)

    def record(task, **updates):
        with lock, (root / "attempts.jsonl").open("a") as f:
            print(json.dumps(dict(task, **updates, ts=stamp())), file=f)
            if updates["phase"] == "PREPARE":
                started.add(task["trial_id"])

    minimum_free = (
        DEFAULTS["reserve_bytes"]
        + jobs * max(t["budget_s"] for t in specs) * RECORDING_BYTES_PER_SECOND
    )

    def worker(slot):
        todo = queues[lanes[slot] if lanes else None]
        while not cancel.is_set() and not halt.is_set():
            try:
                task = todo.get_nowait()
            except queue.Empty:
                break
            a = task["agent"]
            first_attempt = previous.get(task["trial_id"], 0) + 1
            if first_attempt > retries + 1:
                record(task, phase="DEFERRED", reason="retry_budget", attempt=first_attempt)
                return
            for n in range(first_attempt, retries + 2):
                if shutil.disk_usage(base).free < minimum_free:
                    halt.set()
                    record(task, phase="DEFERRED", reason="recording_space", attempt=n)
                    break
                with lock:
                    suspended = a in blocked
                if cancel.is_set() or halt.is_set() or suspended:
                    record(
                        task,
                        phase="DEFERRED",
                        reason="suspended" if suspended else "stopped",
                        attempt=n,
                    )
                    if lanes:
                        return
                    break
                # Only dispatch is gated. The clock of an in-flight attempt is never shortened.
                if deadline is not None and time.time() >= deadline:
                    cutoff_reached.set()
                    record(task, phase="DEFERRED", reason="start_before", attempt=n)
                    return
                trial = Trial(
                    base,
                    **task,
                    preflight_path=checks,
                    config=settings.get(a, {}),
                    slot=slot,
                    cpu_pair=cpu_pairs[slot],
                    attempt=n,
                    cancel=cancel,
                )
                record(task, phase="PREPARE", slot=slot, attempt=n, attempt_id=trial.id)
                result = trial.run()
                phase = result["phase"]
                review = phase == "REVIEW_REQUIRED"
                with lock:
                    failures[a] = failures.get(a, 0) + 1 if phase in RETRYABLE else 0
                    if review:
                        reviews.append(
                            {
                                "agent": a,
                                "trial_id": task["trial_id"],
                                "attempt_id": trial.id,
                                "review_reason": result["review_reason"],
                            }
                        )
                    if review or failures[a] >= 3 or (phase in RETRYABLE and n >= 3):
                        blocked.add(a)
                    if (
                        phase in {"INVALID_ENV", "INVALID_PROTOCOL"}
                        or result["failures"]
                        or not result.get("recording", {}).get("ok")
                    ):
                        halt.set()
                record(
                    task,
                    phase=phase,
                    attempt=n,
                    attempt_id=trial.id,
                    included=result["included"],
                    review_needed=review,
                    review_reason=result.get("review_reason"),
                )
                show(result)
                if phase not in RETRYABLE or n > retries or halt.is_set():
                    break
                delay = 10 * n
                if deadline is not None:
                    delay = max(0, min(delay, deadline - time.time()))
                cancel.wait(delay)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(worker, i) for i in range(jobs)]
        for future in futures:
            future.result()
    unstarted = Counter(t["agent"] for t in table if t["trial_id"] not in started)
    summary = {
        **dispatch,
        "batch": root.name,
        "cancelled": cancel.is_set(),
        "cutoff_reached": cutoff_reached.is_set(),
        "halted": halt.is_set(),
        "suspended": sorted(blocked),
        "review_needed": bool(reviews),
        "reviews": reviews,
        "unqueued": sum(unstarted.values()),
        "unstarted_by_agent": dict(unstarted),
    }
    atomic(root / "summary.json", summary)
    return summary


def main(argv=None):
    args = parser().parse_args(argv)
    for mod in args.plugin:
        importlib.import_module(mod)
    base = args.base.resolve()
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
        show(
            {
                "worlds": list(validate_templates(base)),
                "agents": {
                    k: adapters.preflight(k, settings.get(k, {})) for k in ("codex", "dsh", "agy")
                },
                "plan_cells": len(plan()),
            }
        )
        return
    if op in ("batch", "plan"):
        raw = args.config.read_bytes()
        specs = plan(args.config, args.agents, raw=raw)
        schedule = json.loads(raw).get("schedule", "shared")
        dispatch = dispatch_info(specs, schedule, args.start_before, getattr(args, "jobs", None))
        if op == "plan":
            if args.out:
                with args.out.open("x") as f:
                    json.dump(specs, f, indent=2)
            show(
                {
                    "count": len(specs),
                    "group": "primary" if specs[0].get("primary_sha256") else "acceptance",
                    "hours_max": sum(s["budget_s"] for s in specs) / 3600,
                    "started": 0,
                    **dispatch,
                }
            )
            return
    elif op == "run":
        specs = [
            dict(
                agent=args.agent,
                target=args.target,
                world_id=args.world if args.seed is None else f"seed:{args.seed}",
                budget_s=args.budget,
                acceptance=True,
            )
        ]
        if args.agent == "smoke":
            raise ValueError("Use the smoke subcommand with DEV42")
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
    for s in specs:
        target_prompt(s["target"])
    if op in ("run", "batch", "resume") and not args.execute:
        info = dispatch if op == "batch" else {}
        if op == "batch" and args.continue_batch:
            pending, history = remaining(base, args.continue_batch, specs, args.retries, dispatch)
            first = {}
            for t in pending:
                if t["agent"] in history["exhausted_agents"]:
                    continue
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
        raise PermissionError("Use the operator account with Docker and workspace access")
    cancel = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: cancel.set())
    slots = list(range(args.jobs)) if hasattr(args, "jobs") else [args.slot - 1]
    with slots_locked(base, slots, settings.get("cpu")) as pairs:
        if op == "batch" and args.continue_batch:
            pending, _ = remaining(base, args.continue_batch, specs, args.retries, dispatch)
            if not pending:
                show({"started": 0, "reason": "complete"})
                return
        live = [x for x in specs if x["agent"] != "smoke"]
        if live:
            if any(s["world_id"] in WORLDS for s in live):
                validate_templates(base)

            required = (
                DEFAULTS["reserve_bytes"]
                + len(slots) * max(t["budget_s"] for t in live) * RECORDING_BYTES_PER_SECOND
            )
            if shutil.disk_usage(base).free < required:
                raise OSError("Insufficient recording space for requested concurrency")
            for a in set(s["agent"] for s in live):
                adapters.preflight(a, settings.get(a, {}))
        check = preflight(base, slots, pairs) if live or op == "preflight" else None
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
