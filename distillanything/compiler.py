"""Deterministic compiler passes and content-addressed executable artifacts."""
from dataclasses import replace

from .codec import Invalid, digest, fields, is_digest
from .ir import parse
from .runtime import RUNTIME, run_workflow

PASSES = ("extract", "deduplicate", "fuse")


def _validate_trace(workflow, trace):
    fields(trace, "version runtime workflow_sha256 input_sha256 status events duration_ns output_sha256")
    if (type(trace["version"]) is not int or trace["version"] != 1 or trace["runtime"] != RUNTIME
            or trace["workflow_sha256"] != digest(workflow.document())
            or trace["status"] != "ok" or not is_digest(trace["input_sha256"])
            or not is_digest(trace["output_sha256"]) or type(trace["events"]) is not list
            or len(trace["events"]) != len(workflow.nodes)
            or type(trace["duration_ns"]) is not int or trace["duration_ns"] < 0):
        raise Invalid("extraction requires a complete matching successful trace")
    # Check the commitment chain without retaining raw arguments or results.
    by_id = {"input": trace["input_sha256"]}
    for node, event in zip(workflow.nodes, trace["events"], strict=True):
        fields(event, "node operation_sha256 arguments_sha256 result_sha256 duration_ns effect external_cost_nanos")
        if (event["node"] != node.id or event["operation_sha256"] != digest(node.document())
                or event["arguments_sha256"] != digest([by_id[arg] for arg in node.args])
                or not is_digest(event["result_sha256"])
                or type(event["duration_ns"]) is not int or event["duration_ns"] < 0
                or event["effect"] != "pure" or type(event["external_cost_nanos"]) is not int
                or event["external_cost_nanos"] != 0):
            raise Invalid("trace event violates the operation contract")
        by_id[node.id] = event["result_sha256"]
    if by_id[workflow.output] != trace["output_sha256"]:
        raise Invalid("trace output commitment mismatch")


def extract(workflow, trace):
    if not any(node.observed for node in workflow.nodes):
        return workflow
    if trace is None:
        raise Invalid("observed operations require a trace")
    _validate_trace(workflow, trace)
    return replace(workflow, nodes=tuple(replace(node, observed=False) for node in workflow.nodes))


def deduplicate(workflow):
    known, aliases, retained = {}, {}, []
    for node in workflow.nodes:
        node = replace(node, args=tuple(aliases.get(arg, arg) for arg in node.args))
        key = (node.op, node.args, node.config)
        if not node.observed and key in known:
            aliases[node.id] = known[key]
        else:
            retained.append(node)
            if not node.observed:
                known[key] = node.id
    return replace(workflow, nodes=tuple(retained), output=aliases.get(workflow.output, workflow.output))


def fuse(workflow):
    # Fuse adjacent calls only. This preserves the evaluation order relative to
    # every other operation, including mandatory checks without output consumers.
    consumers = {node.id: 0 for node in workflow.nodes}
    consumers[workflow.output] += 1
    for node in workflow.nodes:
        for arg in node.args:
            if arg in consumers:
                consumers[arg] += 1
    retained = []
    for node in workflow.nodes:
        prev = retained[-1] if retained else None
        if (prev and node.op == prev.op == "string_steps" and not (prev.observed or node.observed)
                and node.args == (prev.id,) and consumers[prev.id] == 1
                and len(prev.config) + len(node.config) <= 16):
            retained[-1] = replace(node, args=prev.args, config=prev.config + node.config)
        else:
            retained.append(node)
    return replace(workflow, nodes=tuple(retained))


def compile_workflow(baseline, trace=None, passes=PASSES):
    baseline = parse(baseline.document())
    selected = tuple(passes)
    if any(name not in PASSES for name in selected) or selected != tuple(p for p in PASSES if p in selected):
        raise Invalid("passes must be unique and in compiler order")
    candidate = baseline
    reports = []
    for name in selected:
        before = candidate
        if name == "extract":
            candidate = extract(candidate, trace)
        elif name == "deduplicate":
            candidate = deduplicate(candidate)
        else:
            candidate = fuse(candidate)
        reports.append({"pass": name, "before": digest(before.document()),
                        "after": digest(candidate.document()), "nodes_before": len(before.nodes),
                        "nodes_after": len(candidate.nodes)})
    candidate = parse(candidate.document())
    body = {"version": 1, "runtime": RUNTIME, "baseline": baseline.document(),
            "baseline_sha256": digest(baseline.document()), "candidate": candidate.document(),
            "candidate_sha256": digest(candidate.document()), "passes": reports,
            "trace_sha256": digest(trace) if trace is not None and any(
                n.observed for n in baseline.nodes) and "extract" in selected else None,
            "rollback_sha256": digest(baseline.document()), "permissions": []}
    return {"sha256": digest(body), "manifest": body}


def compile_plan(artifact):
    fields(artifact, "sha256 manifest")
    body = artifact["manifest"]
    fields(body, "version runtime baseline baseline_sha256 candidate candidate_sha256 passes trace_sha256 rollback_sha256 permissions")
    if (artifact["sha256"] != digest(body) or type(body["version"]) is not int
            or body["version"] != 1 or body["runtime"] != RUNTIME or body["permissions"] != []
            or body["baseline_sha256"] != digest(body["baseline"])
            or body["candidate_sha256"] != digest(body["candidate"])
            or body["rollback_sha256"] != body["baseline_sha256"]):
        raise Invalid("artifact identity or execution contract mismatch")
    baseline, candidate = parse(body["baseline"]), parse(body["candidate"])
    if (baseline.name, baseline.fallback) != (candidate.name, candidate.fallback):
        raise Invalid("candidate changed workflow identity or fallback contract")
    return candidate, baseline


def run(artifact, value):
    candidate, baseline = compile_plan(artifact)
    return run_workflow(candidate, baseline, value)
