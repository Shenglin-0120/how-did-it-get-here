"""Per-attempt token accounting. A provider summary is never another inference."""

import json

from .adapters.usage import normalize as normalize
from .adapters.usage import usage_events

FIELDS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "reasoning_output_tokens",
)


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
        for event, index, values in usage_events(self.agent, kind, data):
            if event == "request":
                if index is None:
                    self.responses += 1
                else:
                    self.expected.add(index)
            elif values is None or (event == "usage" and index is None):
                self.incomplete = True
            elif event == "usage_summary":
                self.conflict |= self.final is not None and values != self.final
                self.final = values
            elif index in self.samples:
                self.conflict |= values != self.samples[index]
            else:
                self.samples[index] = values
                return {"index": index, **values}
        return None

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
