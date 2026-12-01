"""Bounded execution and redacted trace capture for registered pure operations."""
import re
from dataclasses import dataclass
from time import perf_counter_ns
from unicodedata import normalize

from .codec import MAX_INPUT, Invalid, decode, digest, encode
from .ir import ALIAS_BASE_OPS, POINTER_TYPES, Node, pointer_default, pointer_tokens

RUNTIME = "python-pure-v1"
TEXT_STEPS = {
    "strip": str.strip,
    "lower": str.lower,
    "nfc": lambda value: normalize("NFC", value),
    "line_endings": lambda value: value.replace("\r\n", "\n").replace("\r", "\n"),
}

_ARRAY_INDEX = re.compile(r"(?:0|[1-9][0-9]*)\Z")
_TYPE_NAMES = {str: "text", int: "integer", bool: "boolean"}
_MISSING_POINTER = object()

@dataclass(frozen=True)
class Outcome:
    status: str
    value: object = None
    reason: str | None = None
    fallback: bool = False


def check_input(value):
    if type(value) is str and len(value) <= MAX_INPUT:
        if value.isascii():
            return
        try:
            if len(value.encode("utf-8")) <= MAX_INPUT:
                return
        except UnicodeError:
            pass
    raise Invalid("input must be UTF-8 text within the byte budget")


def _json_object(text):
    value = decode(text)
    if type(value) is not dict:
        raise Invalid("JSON object required")
    return value


def _text_field(record, name):
    value = record.get(name)
    if type(value) is not str:
        raise Invalid("required string field missing or invalid")
    return value


def _json_pointer_value(value, tokens, default=None, *, expected_type=str):
    for token in tokens:
        if type(value) is dict:
            if token in value:
                value = value[token]
                continue
        elif type(value) is list and _ARRAY_INDEX.fullmatch(token) is not None:
            index = int(token)
            if index < len(value):
                value = value[index]
                continue
        else:
            raise Invalid("JSON Pointer does not resolve")
        if default is not None:
            return default
        raise Invalid("JSON Pointer does not resolve")
    if expected_type is not None and type(value) is not expected_type:
        raise Invalid(f"JSON Pointer must resolve to {_TYPE_NAMES[expected_type]}")
    return value


def _resolve_pointer(value, paths, *, expected_type):
    for index, tokens in enumerate(paths):
        found = _json_pointer_value(value, tokens, _MISSING_POINTER, expected_type=expected_type)
        if found is not _MISSING_POINTER:
            return index, found
    return None, None


def _json_first_pointer_value(value, paths, default=None, *, expected_type=str):
    index, found = _resolve_pointer(value, paths, expected_type=expected_type)
    if index is not None:
        return found
    if default is not None:
        return default
    raise Invalid("JSON Pointer does not resolve")


def _alias_selector(node):
    base = ALIAS_BASE_OPS[node.op]
    mode, literal, *paths = node.config
    tokens = tuple(pointer_tokens(path) for path in paths)
    default = pointer_default(base, ("", literal)) if mode == "default" else None
    expected_type = POINTER_TYPES[base]
    return lambda value: _json_first_pointer_value(value, tokens, default, expected_type=expected_type)


def _operate(node, values):
    value = values[node.args[0]]
    if node.op == "json_object":
        return _json_object(value)
    if node.op == "text_field":
        return _text_field(value, node.config[0])
    if node.op in POINTER_TYPES:
        return _json_pointer_value(value, pointer_tokens(node.config[0]), pointer_default(node.op, node.config),
                                   expected_type=POINTER_TYPES[node.op])
    if node.op in ALIAS_BASE_OPS:
        return _alias_selector(node)(value)
    if node.op == "bundle":
        return {key: values[arg] for key, arg in zip(node.config, node.args, strict=True)}
    for step in node.config:
        value = TEXT_STEPS[step](value)
    return value


def _observed_call(node, values):
    # Model the existing typed serialization boundary for pure tools. This
    # runner has no external transport or provider credentials.
    request = decode(encode({"node": node.document(), "values": {
        arg: values[arg] for arg in node.args
    }}), max_depth=68)
    raw = request["node"]
    operation = Node(raw["id"], raw["op"], tuple(raw["args"]), tuple(raw["config"]))
    return decode(encode(_operate(operation, request["values"])))


def execute(workflow, value, events=None):
    try:
        check_input(value)
        values = {"input": value}
        for node in workflow.nodes:
            started = perf_counter_ns() if events is not None else 0
            result = _observed_call(node, values) if node.observed else _operate(node, values)
            if events is not None:
                elapsed = perf_counter_ns() - started
                events.append({
                    "node": node.id, "operation_sha256": digest(node.document()),
                    "arguments_sha256": digest([digest(values[arg]) for arg in node.args]),
                    "result_sha256": digest(result), "duration_ns": elapsed,
                    "effect": "pure", "external_cost_nanos": 0,
                })
            values[node.id] = result
    except Invalid as exc:
        return Outcome("inconclusive", reason=str(exc))
    return Outcome("ok", values[workflow.output])


def capture(workflow, value):
    check_input(value)
    events = []
    start = perf_counter_ns()
    outcome = execute(workflow, value, events)
    elapsed = perf_counter_ns() - start
    return {"version": 1, "runtime": RUNTIME, "workflow_sha256": digest(workflow.document()),
            "input_sha256": digest(value), "status": outcome.status, "events": events,
            "duration_ns": elapsed,
            "output_sha256": digest(outcome.value) if outcome.status == "ok" else None}


def run_workflow(candidate, baseline, value):
    outcome = execute(candidate, value)
    if outcome.status == "ok" or candidate.fallback != "baseline_once":
        return outcome
    return _as_fallback(execute(baseline, value))


def _bind(node, indexes):
    args = tuple(indexes[arg] for arg in node.args)
    position = args[0]
    if node.op == "json_object":
        return lambda slots: _json_object(slots[position])
    if node.op == "text_field":
        key = node.config[0]
        return lambda slots: _text_field(slots[position], key)
    if node.op in POINTER_TYPES:
        tokens = pointer_tokens(node.config[0])
        default = pointer_default(node.op, node.config)
        expected_type = POINTER_TYPES[node.op]
        return lambda slots: _json_pointer_value(slots[position], tokens, default, expected_type=expected_type)
    if node.op in ALIAS_BASE_OPS:
        select = _alias_selector(node)
        return lambda slots: select(slots[position])
    if node.op == "bundle":
        pairs = tuple(zip(node.config, args, strict=True))
        return lambda slots: {key: slots[index] for key, index in pairs}
    steps = tuple(TEXT_STEPS[name] for name in node.config)

    def apply(slots):
        value = slots[position]
        for step in steps:
            value = step(value)
        return value

    return apply


def _prepare_text(steps):
    def apply(value):
        for step in steps:
            value = step(value)
        return value

    transform = steps[0] if len(steps) == 1 else apply

    def prepared(value):
        try:
            check_input(value)
            return Outcome("ok", transform(value))
        except Invalid as exc:
            return Outcome("inconclusive", reason=str(exc))

    return prepared


def prepare(workflow):
    """Bind a validated pure workflow once for repeated inputs."""
    if any(node.observed for node in workflow.nodes):
        return lambda value: execute(workflow, value)
    if len(workflow.nodes) == 1 and workflow.nodes[0].op == "string_steps":
        return _prepare_text(tuple(TEXT_STEPS[name] for name in workflow.nodes[0].config))
    indexes = {"input": 0}
    steps = []
    for node in workflow.nodes:
        steps.append(_bind(node, indexes))
        indexes[node.id] = len(steps)
    position = indexes[workflow.output]

    def prepared(value):
        try:
            check_input(value)
            slots = [value]
            for step in steps:
                slots.append(step(slots))
            return Outcome("ok", slots[position])
        except Invalid as exc:
            return Outcome("inconclusive", reason=str(exc))

    return prepared


def _as_fallback(outcome):
    return Outcome(outcome.status, outcome.value, outcome.reason, fallback=True)


def with_fallback(candidate, baseline):
    """Compose a pair of runners with a single fallback attempt."""
    def run(value):
        outcome = candidate(value)
        if outcome.status == "ok":
            return outcome
        return _as_fallback(baseline(value))
    return run
