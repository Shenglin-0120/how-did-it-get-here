"""Translate archived CLI events and public plugin usage events into the same counters."""

from .host import CLAUDE_MODELS, MESSAGES_AGENTS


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
    # Codex includes cache hits in input. The deployed agy and Messages
    # clients report cache reads separately from their regular input counters.
    if agent == "agy" or agent in MESSAGES_AGENTS:
        inputs += (cached or 0) + (written or 0)
    return {
        "input_tokens": inputs,
        "output_tokens": outputs,
        "total_tokens": inputs + outputs,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": written,
        "reasoning_output_tokens": reasoning,
    }


def usage_events(agent, kind, data):
    """Yield request, usage or usage_summary records without modifying the source event."""
    index = _count(data, "request_id")
    raw = data.get("usage")
    state = data.get("state")
    if kind == "request" and index is not None:
        yield "request", index, None
    elif kind in ("usage", "usage_summary"):
        # The common event format already includes cache hits in input.
        yield kind, index, normalize(None, raw)
    elif agent in MESSAGES_AGENTS and kind == "response":
        if index is not None:
            yield "request", index, None
        if data.get("complete") is True:
            yield "usage", index, normalize(agent, raw)
    elif (agent == "codex" or agent in CLAUDE_MODELS) and kind == "turn" and state == "end":
        yield "usage_summary", None, normalize(agent, raw)
    elif agent == "agy":
        if kind == "response" and data.get("source") == "generation_log":
            yield "request", None, None
        elif kind == "turn" and raw:
            if state == "step_update":
                yield "usage", _count(data, "step_index", "index"), normalize(agent, raw)
            elif state == "result":
                yield "usage_summary", None, normalize(agent, raw)
