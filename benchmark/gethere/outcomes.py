"""Pure adjudication and retry policy shared by live trials and the batch ledger."""

SCORED = {"SUCCESS", "TIMEOUT", "AGENT_FAILED"}
INTERRUPTIONS = {"INVALID_SERVICE", "INVALID_CLI"}


def verdict(trigger, report):
    if trigger in {"INVALID_ENV", "INVALID_PROTOCOL", "CANCELLED"}:
        return trigger
    if not report.get("finalized"):
        return "INVALID_ENV"
    if not report.get("integrity_ok"):
        return "INVALID_PROTOCOL"
    if trigger in INTERRUPTIONS:
        return trigger
    if report.get("verified_target_reached"):
        return "SUCCESS"
    return "INVALID_ENV" if trigger == "TARGET" else trigger


def retryable(phase, reason=None):
    """Only transient service errors and abnormal CLI exits warrant automatic retries."""
    if phase != "INVALID_SERVICE":
        return phase == "INVALID_CLI"
    if not isinstance(reason, str):
        return True
    if reason in {"authentication", "configuration"}:
        return False
    if reason.startswith("http_4"):
        return reason in {"http_408", "http_425", "http_429"}
    return True


def outcome(phase, reason=None):
    """Keep the detailed phase for existing ledgers and expose five public outcomes."""
    invalid = phase not in SCORED and phase != "CANCELLED"
    review = phase == "REVIEW_REQUIRED"
    if review:
        reason = "zero_console_calls"
    return dict(
        status="INVALID" if invalid else phase,
        phase=phase,
        reason=(reason or phase.lower()) if invalid else None,
        retryable=retryable(phase, reason),
        review_needed=review,
        review_reason=reason if review else None,
    )
