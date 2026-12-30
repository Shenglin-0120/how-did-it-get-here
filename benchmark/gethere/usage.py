"""Per-attempt token accounting. A provider summary is never another inference."""

import json


FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "reasoning_output_tokens",
)


def _count(raw, *names):
    for name in names:
        if name in raw:
            value = raw[name]
            return value if type(value) is int and value >= 0 else None
    return None


def normalize(agent, raw):
    """Count input including reported cache reads/writes, plus output including reasoning."""
    if not isinstance(raw, dict):
        return None
    inputs = _count(raw, "input_tokens", "inputTokens")
    outputs = _count(raw, "output_tokens", "outputTokens")
    if inputs is None or outputs is None:
        return None
    cached = _count(
        raw, "cached_input_tokens", "cache_read_input_tokens", "cache_read_tokens", "cacheReadTokens"
    )
    written = _count(raw, "cache_write_input_tokens", "cache_creation_input_tokens")
    reasoning = _count(raw, "reasoning_output_tokens", "thinking_tokens")
    # Codex includes cache hits in input. The deployed agy and DSH Messages
    # clients report cache reads separately from their regular input counters.
    if agent in ("agy", "dsh"):
        inputs += (cached or 0) + (written or 0)
    return {
        "input_tokens": inputs,
        "output_tokens": outputs,
        "total_tokens": inputs + outputs,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": written,
        "reasoning_output_tokens": reasoning,
    }


class TokenMeter:
    """Consume only the raw adapter stream. The same reducer works on archived runs."""

    def __init__(self, agent):
        self.agent = agent
        self.samples = {}
        self.expected = set()
        self.responses = 0
        self.final = None
        self.conflict = False
        self.incomplete = False

    def observe(self, kind, data):
        state = data.get("state")
        index = _count(data, "request_id")
        if self.agent == "dsh":
            if kind in ("request", "response") and index is not None:
                self.expected.add(index)
            if kind != "response" or data.get("complete") is not True:
                return None
        elif self.agent == "agy":
            if kind == "response" and data.get("source") == "generation_log":
                self.responses += 1
            if kind != "turn" or state not in ("step_update", "result") or not data.get("usage"):
                return None
            index = _count(data, "step_index", "index")
        elif self.agent == "codex":
            if kind != "usage" and not (kind == "turn" and state == "end"):
                return None
        else:
            return None

        values = normalize(self.agent, data.get("usage"))
        if values is None:
            self.incomplete = True
            return None
        if kind == "turn" and state in ("end", "result"):
            if self.final is not None and values != self.final:
                self.conflict = True
            self.final = values
            return None
        if index is None:
            self.incomplete = True
            return None
        if index in self.samples:
            self.conflict |= values != self.samples[index]
            return None
        self.samples[index] = values
        return {"index": index, **values}

    def summary(self):
        n = len(self.samples)
        gaps = max(len(self.expected.difference(self.samples)), self.responses - n)
        totals = {}
        for key in FIELDS:
            values = [row[key] for row in self.samples.values()]
            totals[key] = sum(values) if values and None not in values else None
        if not n and self.final:
            totals = dict(self.final)
        coverage = "observed" if n else "missing"
        if self.final:
            coverage = "reconciled" if n else "summary_only"
        if (gaps or self.incomplete) and n:
            coverage = "partial"
        if self.conflict or (
            self.final
            and any(
                v is not None and self.final[k] is not None and self.final[k] != v
                for k, v in totals.items()
            )
        ):
            coverage = "mismatch"
        result = {"coverage": coverage, "samples": n, "known_gaps": gaps, **totals}
        if coverage == "mismatch" and self.final:
            result["reported_summary"] = self.final
        return result


def replay(root):
    """Rebuild the counters without changing sealed evidence or counting derived rows twice."""
    status = json.loads((root / "status.json").read_bytes())
    meter = TokenMeter(status["agent"])
    path = root / "driver/events.jsonl"
    if path.is_file():
        start = status["start_ns"]
        deadline = start + status["budget_s"] * 1_000_000_000
        end = min(status.get("end_ns", deadline), deadline)
        with path.open() as events:
            for line in events:
                if not line.endswith("\n"):
                    meter.incomplete = True
                    break
                row = json.loads(line)
                if not row["kind"].startswith("adapter."):
                    continue
                ns = row["host_mono_ns"]
                if not start <= ns < end:
                    continue
                meter.observe(row["kind"][8:], row["data"])
    info = {
        k: status.get(k)
        for k in ("attempt_id", "agent", "world_id", "target", "phase", "included", "wall_ms")
    }
    if info["wall_ms"] is None and "remaining_s" in status:
        info["wall_ms"] = round((status["budget_s"] - status["remaining_s"]) * 1000)
    return dict(info, tokens=meter.summary())
