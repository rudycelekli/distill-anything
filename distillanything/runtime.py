"""Bounded execution and redacted trace capture for registered pure operations."""
from dataclasses import dataclass
from time import perf_counter_ns

from .codec import MAX_INPUT, Invalid, decode, digest, encode
from .ir import Node

RUNTIME = "python-pure-v1"
TEXT_STEPS = {
    "strip": str.strip,
    "lower": str.lower,
    "line_endings": lambda value: value.replace("\r\n", "\n").replace("\r", "\n"),
}


@dataclass(frozen=True)
class Outcome:
    status: str
    value: object = None
    reason: str | None = None
    fallback: bool = False


def check_input(value):
    try:
        if type(value) is str and len(value.encode("utf-8")) <= MAX_INPUT:
            return
    except UnicodeError:
        pass
    raise Invalid("input must be UTF-8 text within the byte budget")


def _operate(node, values):
    value = values[node.args[0]]
    if node.op == "json_object":
        decoded = decode(value)
        if type(decoded) is not dict:
            raise Invalid("JSON object required")
        return decoded
    if node.op == "text_field":
        result = value.get(node.config[0])
        if type(result) is not str:
            raise Invalid("required string field missing or invalid")
        return result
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
            started = perf_counter_ns()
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
    result = execute(baseline, value)
    return Outcome(result.status, result.value, result.reason, fallback=True)
