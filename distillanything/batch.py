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


def compare_workflows(source, baseline, candidate, *, raw_input=False):
    """Compare complete bounded JSONL outcomes without retaining inputs or values."""
    evaluate = _evaluate_raw if raw_input else _evaluate
    changed = dict.fromkeys(("ok_to_ok", "ok_to_inconclusive", "inconclusive_to_ok",
                            "inconclusive_to_inconclusive"), 0)
    rows = matches = baseline_ok = candidate_ok = 0
    first_difference = None
    for rows, raw in enumerate(_input_lines(source), 1):
        left, left_refused = _bounded_result(rows, evaluate(raw, baseline))
        right, right_refused = _bounded_result(rows, evaluate(raw, candidate))
        baseline_ok += not left_refused
        candidate_ok += not right_refused
        if left == right:
            matches += 1
            continue
        if first_difference is None:
            first_difference = rows
        before = "inconclusive" if left_refused else "ok"
        after = "inconclusive" if right_refused else "ok"
        changed[f"{before}_to_{after}"] += 1
    if not rows:
        status, code = "inconclusive", 3
    elif first_difference is not None:
        status, code = "mismatch", 4
    else:
        status, code = "match", 0
    return {"version": 1, "scope": "exact comparison of two bounded workflow outputs",
            "status": status, "rows": rows, "exact_matches": matches,
            "baseline_ok": baseline_ok, "candidate_ok": candidate_ok,
            "first_difference_line": first_difference, "changed_rows_by_transition": changed}, code
