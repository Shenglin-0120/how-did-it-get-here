"""One FIFO per worker group. A slot owns at most one trial at a time."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor

from .evidence import atomic, digest
from .outcomes import INTERRUPTIONS, outcome, retryable
from .runtime import MAX_SLOTS, Trial, read, recording_space, stamp


def dispatch_info(specs, schedule, start_before, jobs=None, workers=None, *, backend="docker"):
    if schedule not in ("shared", "per_agent"):
        raise ValueError("Unknown schedule")
    agents = list(dict.fromkeys(t["agent"] for t in specs))
    if workers:
        if len(workers) > MAX_SLOTS or set(workers) != set(agents):
            raise ValueError("Workers must match the selected adapters and fit available slots")
        schedule = "per_agent"
    lanes = list(workers or agents) if schedule == "per_agent" else []
    if backend == "native" and (len(lanes) > 1 or jobs not in (None, 1)):
        raise ValueError("Native has one slot. Select a single queue with --workers AGENT")
    if lanes and jobs is not None and jobs != len(lanes):
        raise ValueError("Use one job per agent or explicitly assign one worker per slot")
    return dict(
        backend=backend,
        schedule=schedule,
        slot_agents=lanes,
        jobs=jobs or len(lanes) or 1,
        start_before=start_before.isoformat() if start_before else None,
    )


def remaining(base, name, specs, retries, dispatch):
    """Read a closed batch without changing its ledger or renewing any trial's retry budget."""
    if not re.fullmatch(r"batch_[0-9a-f]{14}", name) or dispatch["schedule"] != "per_agent":
        raise ValueError("Expected a primary per-agent batch ID")
    parent = base / name
    old = read(parent / "plan.json")
    summary = read(parent / "summary.json")
    if summary["batch"] != name or summary["review_needed"]:
        raise ValueError("Batch not cleared for continuation")
    if old.get("backend", "docker") != dispatch["backend"]:
        raise ValueError("Keep the original batch backend")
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
    # Old ledgers only tracked attempts. Preserve their already-consumed budget.
    errors = Counter(old.get("errors_before", counts))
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
        if row["included"] and "expected_model" in task:
            expected["model"] = task["expected_model"]
        if (
            not expected.items() <= status.items()
            or status.get("backend", "docker") != dispatch["backend"]
            or row["attempt"] != expected["attempt"]
            or digest(run / "status.json")
            != read(run / "driver/evidence.json")["sha256"]["status.json"]
        ):
            raise ValueError(f"Attempt record mismatch: {aid}")
        if status["included"]:
            del pending[key]
            counts.pop(key, None)
            errors.pop(key, None)
        elif status["phase"] in INTERRUPTIONS | {"INVALID_ENV", "CANCELLED"}:
            counts[key] = status["attempt"]
            if retryable(status["phase"], status.get("reason")):
                errors[key] += 1
        else:
            raise ValueError(f"Review required: {aid}")
    if active:
        raise ValueError("Unfinished attempt")
    exhausted = {key for key in pending if errors[key] > retries}
    return [task for key, task in pending.items() if key not in exhausted], {
        "continued_from": name,
        "attempts_before": counts,
        "parent_plan_sha256": digest(parent / "plan.json"),
        "parent_attempts_sha256": digest(ledger),
        "errors_before": dict(errors),
        "exhausted_trials": sorted(exhausted),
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
    workers=None,
    report=None,
    backend="docker",
):
    preflight = read(checks)
    if preflight.get("backend", "docker") != backend:
        raise ValueError("Preflight backend mismatch")
    jobs = len(preflight["slots"])
    if not 1 <= jobs <= len(cpu_pairs) or preflight.get("all_healthy") is False:
        raise ValueError("No valid preflight for the assigned slots")
    dispatch = dispatch_info(specs, schedule, start_before, jobs, workers, backend=backend)
    lanes = dispatch["slot_agents"]
    if continuation:
        table, history = remaining(base, continuation, specs, retries, dispatch)
        if not table:
            return {"started": 0, "review_needed": False, **history}
    else:
        table = [dict(s, trial_id=secrets.token_hex(8)) for s in specs]
        history = {}
    deadline = start_before.timestamp() if start_before else None
    prefix = "batch_" if all(t.get("primary_sha256") for t in specs) else "qa_batch_"
    root = base / (prefix + secrets.token_hex(7))
    root.mkdir(mode=0o700)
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
    ledger = root / "attempts.jsonl"
    ledger.touch()
    queues = defaultdict(deque)
    for task in table:
        queues[task["agent"] if lanes else None].append(task)
    minimum = recording_space(max(t["budget_s"] for t in specs), jobs)
    started, blocked = set(), set()
    consecutive, results = Counter(), Counter()
    reviews = []
    halt, cutoff = threading.Event(), threading.Event()
    lock = threading.Lock()

    def record(task, **fields):
        with ledger.open("a") as f:
            print(json.dumps(dict(task, **fields, ts=stamp())), file=f)

    def run_task(task, slot):
        agent, key = task["agent"], task["trial_id"]
        number = history.get("attempts_before", {}).get(key, 0)
        errors = history.get("errors_before", {}).get(key, 0)
        while True:
            number += 1
            # One lock covers admission and the ledger, never the trial or backoff.
            with lock:
                if agent in blocked:
                    reason = "suspended"
                elif halt.is_set() or cancel.is_set():
                    reason = "stopped"
                elif deadline is not None and time.time() >= deadline:
                    cutoff.set()
                    reason = "start_before"
                elif shutil.disk_usage(base).free < minimum:
                    halt.set()
                    reason = "recording_space"
                else:
                    reason = None
                if reason:
                    record(task, phase="DEFERRED", reason=reason, attempt=number, slot=slot)
                    return
                trial = Trial(
                    base,
                    **task,
                    backend=backend,
                    config=settings.get(agent, {}),
                    slot=slot,
                    cpu_pair=cpu_pairs[slot],
                    preflight_path=checks,
                    attempt=number,
                    cancel=cancel,
                )
                started.add(key)
                identity = dict(task, attempt=number, attempt_id=trial.id, slot=slot)
                record(identity, phase="PREPARE")
            result = trial.run()
            phase = result["phase"]
            decision = outcome(phase, result.get("reason"))
            retry = decision["retryable"]
            with lock:
                results[phase] += 1
                consecutive[agent] = consecutive[agent] + 1 if retry else 0
                if decision["review_needed"]:
                    reviews.append(
                        dict(
                            agent=agent,
                            trial_id=key,
                            attempt_id=trial.id,
                            review_reason=decision["review_reason"],
                        )
                    )
                if (
                    decision["review_needed"]
                    or consecutive[agent] >= 3
                    or (phase in INTERRUPTIONS and not retry)
                ):
                    blocked.add(agent)
                if (
                    phase in {"INVALID_ENV", "INVALID_PROTOCOL"}
                    or result["failures"]
                    or not result.get("recording", {}).get("ok")
                ):
                    halt.set()
                record(identity, included=result["included"], **decision)
                retry = retry and agent not in blocked and not halt.is_set()
            if report:
                report(result)
            if not retry or errors >= retries:
                return
            errors += 1
            delay = 10 * errors
            cancel.wait(delay if deadline is None else max(0, min(delay, deadline - time.time())))

    def worker(slot):
        lane = lanes[slot] if lanes else None
        todo = queues[lane]
        while not (cancel.is_set() or halt.is_set() or cutoff.is_set()):
            with lock:
                if not todo or lane in blocked:
                    return
                task = todo.popleft()
            try:
                run_task(task, slot)
            except Exception:
                halt.set()
                raise

    if jobs == 1:
        # Native's instance lease belongs to the calling context.
        worker(0)
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(worker, range(jobs)))
    unstarted = Counter(t["agent"] for t in table if t["trial_id"] not in started)
    summary = dict(
        **dispatch,
        batch=root.name,
        cancelled=cancel.is_set(),
        cutoff_reached=cutoff.is_set(),
        halted=halt.is_set(),
        suspended=sorted(blocked),
        outcomes=dict(results),
        review_needed=bool(reviews),
        reviews=reviews,
        unqueued=sum(unstarted.values()),
        unstarted_by_agent=dict(unstarted),
    )
    atomic(root / "summary.json", summary)
    return summary
