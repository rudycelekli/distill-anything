"""Run prepared artifacts over a bounded, ordered UTF-8 JSON Lines stream."""
from hashlib import sha256

from .codec import DocumentTooLarge, MAX_DOCUMENT, MAX_INPUT, Invalid, decode, encode, is_digest
from .runtime import Outcome, check_input

# Each ASCII input byte can become six JSON bytes, plus quotes and CRLF.
MAX_RECORD_BYTES = 6 * MAX_INPUT + 4


def _input_lines(stream, *, hasher=None):
    if hasher is None:
        readline = stream.readline
    else:
        def readline(limit):
            raw = stream.readline(limit)
            hasher.update(raw)
            return raw

    while raw := readline(MAX_RECORD_BYTES + 1):
        if len(raw) > MAX_RECORD_BYTES:
            while raw and not raw.endswith(b"\n"):
                raw = readline(MAX_RECORD_BYTES + 1)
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
    return data, outcome


def stream_batch(source, destination, runner, *, flush=False, raw_input=False):
    """Write one result per physical input line and return the refusal count."""
    refused = 0
    evaluate = _evaluate_raw if raw_input else _evaluate
    for number, raw in enumerate(_input_lines(source), 1):
        data, outcome = _bounded_result(number, evaluate(raw, runner))
        destination.write(data)
        if flush:
            destination.flush()
        refused += outcome.status != "ok"
    return refused


def compare_workflows(source, baseline, candidate, *, raw_input=False, expected_input_sha256=None):
    """Compare complete bounded JSONL outcomes without retaining inputs or values."""
    evaluate = _evaluate_raw if raw_input else _evaluate
    hasher = None
    if expected_input_sha256 is not None:
        if not is_digest(expected_input_sha256):
            raise Invalid("expected a lowercase input SHA-256 commitment")
        hasher = sha256()
    changed = dict.fromkeys(("ok_to_ok", "ok_to_inconclusive", "inconclusive_to_ok",
                            "inconclusive_to_inconclusive"), 0)
    components = dict.fromkeys(("status", "value", "reason", "fallback"), 0)
    first_by_component = dict.fromkeys(components)
    rows = matches = baseline_ok = candidate_ok = 0
    first_difference = None
    for rows, raw in enumerate(_input_lines(source, hasher=hasher), 1):
        left, left_outcome = _bounded_result(rows, evaluate(raw, baseline))
        right, right_outcome = _bounded_result(rows, evaluate(raw, candidate))
        baseline_ok += left_outcome.status == "ok"
        candidate_ok += right_outcome.status == "ok"
        if left == right:
            matches += 1
            continue
        if first_difference is None:
            first_difference = rows
        before = "ok" if left_outcome.status == "ok" else "inconclusive"
        after = "ok" if right_outcome.status == "ok" else "inconclusive"
        changed[f"{before}_to_{after}"] += 1
        unequal = {"status": left_outcome.status != right_outcome.status,
                   "value": encode(left_outcome.value) != encode(right_outcome.value),
                   "reason": left_outcome.reason != right_outcome.reason,
                   "fallback": left_outcome.fallback != right_outcome.fallback}
        for name, differs in unequal.items():
            if differs:
                components[name] += 1
                if first_by_component[name] is None:
                    first_by_component[name] = rows
    if hasher is not None and hasher.hexdigest() != expected_input_sha256:
        raise Invalid("comparison input does not match its expected SHA-256")
    if not rows:
        status, code = "inconclusive", 3
    elif first_difference is not None:
        status, code = "mismatch", 4
    else:
        status, code = "match", 0
    return {"version": 1, "scope": "exact comparison of two bounded workflow outputs",
            "status": status, "rows": rows, "exact_matches": matches,
            "baseline_ok": baseline_ok, "candidate_ok": candidate_ok,
            "first_difference_line": first_difference, "changed_rows_by_transition": changed,
            "changed_rows_by_component": components, "first_changed_line_by_component": first_by_component,
            **({"input_sha256": expected_input_sha256} if hasher is not None else {})}, code
