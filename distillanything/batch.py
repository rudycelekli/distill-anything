"""Run prepared artifacts over a bounded, ordered UTF-8 JSON Lines stream."""
from .codec import DocumentTooLarge, MAX_DOCUMENT, MAX_INPUT, Invalid, decode, encode
from .runtime import Outcome, check_input

# Each ASCII input byte can become six JSON bytes, plus quotes and CRLF.
MAX_RECORD_BYTES = 6 * MAX_INPUT + 4


def _input_lines(stream):
    while raw := stream.readline(MAX_RECORD_BYTES + 1):
        if len(raw) > MAX_RECORD_BYTES:
            while raw and not raw.endswith(b"\n"):
                raw = stream.readline(MAX_RECORD_BYTES + 1)
            yield None
        else:
            yield raw


def _evaluate(raw, runner):
    if raw is None:
        return Outcome("inconclusive", reason="JSONL input record exceeds the wire byte limit")
    try:
        value = decode(raw.decode("utf-8"))
    except (Invalid, UnicodeError):
        return Outcome("inconclusive", reason="expected a UTF-8 JSON string")
    return _run_text(value, runner)


def _evaluate_raw(raw, runner):
    if raw is None:
        return Outcome("inconclusive", reason="JSONL input record exceeds the wire byte limit")
    if raw.endswith(b"\n"):
        raw = raw[:-2] if raw.endswith(b"\r\n") else raw[:-1]
    try:
        value = raw.decode("utf-8")
    except UnicodeError:
        return Outcome("inconclusive", reason="expected a UTF-8 text line")
    return _run_text(value, runner)


def _run_text(value, runner):
    try:
        check_input(value)
    except Invalid as exc:
        return Outcome("inconclusive", reason=str(exc))
    return runner(value)


def _result_bytes(line, outcome):
    record = {"line": line, "status": outcome.status, "value": outcome.value,
              "reason": outcome.reason, "fallback": outcome.fallback}
    return encode(record, limit=MAX_DOCUMENT - 1) + b"\n"


def _bounded_result(line, outcome):
    try:
        data = _result_bytes(line, outcome)
    except DocumentTooLarge:
        outcome = Outcome("inconclusive", reason="batch result exceeds the JSONL output byte limit",
                          fallback=outcome.fallback)
        data = _result_bytes(line, outcome)
    return data, outcome.status != "ok"


def stream_batch(source, destination, runner, *, flush=False, raw_input=False):
    """Write one result per physical input line and return the refusal count."""
    refused = 0
    evaluate = _evaluate_raw if raw_input else _evaluate
    for number, raw in enumerate(_input_lines(source), 1):
        data, rejected = _bounded_result(number, evaluate(raw, runner))
        destination.write(data)
        if flush:
            destination.flush()
        refused += rejected
    return refused
