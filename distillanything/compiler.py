"""Deterministic compiler passes and content-addressed executable artifacts."""
from dataclasses import replace

from .codec import Invalid, digest, encode, fields, is_digest
from .ir import MAX_STEPS, OPS, parse
from .runtime import RUNTIME, prepare, run_workflow, with_fallback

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
    return _extract_registered(workflow)


def _extract_registered(workflow):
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
                and len(prev.config) + len(node.config) <= MAX_STEPS):
            retained[-1] = replace(node, args=prev.args, config=prev.config + node.config)
        else:
            retained.append(node)
    return replace(workflow, nodes=tuple(retained))


def _validate_passes(selected):
    if selected != tuple(p for p in PASSES if p in selected):
        raise Invalid("passes must be unique and in compiler order")


def _requires_trace(workflow, selected):
    return "extract" in selected and any(node.observed for node in workflow.nodes)


def _apply_passes(baseline, selected, baseline_hash):
    passes = {"extract": _extract_registered, "deduplicate": deduplicate, "fuse": fuse}
    candidate = baseline
    candidate_hash = baseline_hash
    reports = []
    for name in selected:
        before_hash, nodes_before = candidate_hash, len(candidate.nodes)
        candidate = passes[name](candidate)
        candidate_hash = digest(candidate.document())
        reports.append({"pass": name, "before": before_hash, "after": candidate_hash,
                        "nodes_before": nodes_before, "nodes_after": len(candidate.nodes)})
    return candidate, candidate_hash, reports


def inspect_workflow(workflow, trace=None):
    """Report typed dependencies and planning changes without running the workflow."""
    workflow = parse(workflow.document())
    sha = digest(workflow.document())
    requires_trace = _requires_trace(workflow, PASSES)
    if trace is not None:
        _validate_trace(workflow, trace)
    trace_status = "verified" if trace is not None else ("required" if requires_trace else "not_required")
    available = PASSES[1:] if trace_status == "required" else PASSES
    planned, _, reports = _apply_passes(workflow, available, sha)
    contributes = {workflow.output}
    for node in reversed(workflow.nodes):
        if node.id in contributes:
            contributes.update(node.args)
    result = {
        "version": 1, "runtime": RUNTIME, "workflow_sha256": sha, "name": workflow.name,
        "fallback": workflow.fallback, "permissions": [],
        "input": {"id": "input", "type": "text"},
        "output": {"id": workflow.output},
        "trace_status": trace_status,
        "nodes": [dict(node.document(), input_type=OPS[node.op][0], output_type=OPS[node.op][1],
                       on_output_path=node.id in contributes) for node in workflow.nodes],
        "plan": {"passes": reports, "node_count": len(planned.nodes), "output": planned.output},
    }
    result["output"]["type"] = next(row["output_type"] for row in result["nodes"]
                                    if row["id"] == workflow.output)
    if trace_status == "required":
        hypothetical, _, preview = _apply_passes(workflow, PASSES, sha)
        result["plan_if_trace_verified"] = {"passes": preview, "node_count": len(hypothetical.nodes),
                                           "output": hypothetical.output}
    return result


def compile_workflow(baseline, trace=None, passes=PASSES):
    baseline_document = baseline.document()
    baseline = parse(baseline_document)
    baseline_hash = digest(baseline_document)
    selected = tuple(passes)
    _validate_passes(selected)
    trace_hash = None
    if _requires_trace(baseline, selected):
        if trace is None:
            raise Invalid("observed operations require a trace")
        _validate_trace(baseline, trace)
        trace_hash = digest(trace)
    candidate, candidate_hash, reports = _apply_passes(baseline, selected, baseline_hash)
    candidate_document = candidate.document()
    parse(candidate_document)
    body = {"version": 1, "runtime": RUNTIME, "baseline": baseline_document,
            "baseline_sha256": baseline_hash, "candidate": candidate_document,
            "candidate_sha256": candidate_hash, "passes": reports,
            "trace_sha256": trace_hash, "rollback_sha256": baseline_hash, "permissions": []}
    return {"sha256": digest(body), "manifest": body}


def compile_plan(artifact, *, expected_sha256=None, trace=None):
    """Replay declared passes, optionally checking a trusted pin and the original trace."""
    fields(artifact, "sha256 manifest")
    body = artifact["manifest"]
    fields(body, "version runtime baseline baseline_sha256 candidate candidate_sha256 passes trace_sha256 rollback_sha256 permissions")
    if expected_sha256 is not None and (
        not is_digest(expected_sha256) or artifact["sha256"] != expected_sha256
    ):
        raise Invalid("artifact does not match expected SHA-256")
    if (artifact["sha256"] != digest(body) or type(body["version"]) is not int
            or body["version"] != 1 or body["runtime"] != RUNTIME or body["permissions"] != []
            or body["baseline_sha256"] != digest(body["baseline"])
            or body["candidate_sha256"] != digest(body["candidate"])
            or body["rollback_sha256"] != body["baseline_sha256"]):
        raise Invalid("artifact identity or execution contract mismatch")
    baseline = parse(body["baseline"])
    reports = body["passes"]
    if type(reports) is not list or len(reports) > len(PASSES):
        raise Invalid("invalid compiler pass lineage")
    for report in reports:
        fields(report, "pass before after nodes_before nodes_after")
    selected = tuple(report["pass"] for report in reports)
    _validate_passes(selected)
    trace_hash = body["trace_sha256"]
    if _requires_trace(baseline, selected):
        if not is_digest(trace_hash):
            raise Invalid("extraction requires a trace commitment")
    elif trace_hash is not None:
        raise Invalid("trace commitment has no corresponding extraction")
    if trace is not None:
        if trace_hash != digest(trace):
            raise Invalid("trace does not match artifact commitment")
        _validate_trace(baseline, trace)
    candidate, candidate_hash, expected_reports = _apply_passes(
        baseline, selected, body["baseline_sha256"],
    )
    # Compare canonical JSON so Python's bool/int and int/float equality
    # cannot make forged counts compare equal to actual pass metadata.
    if candidate_hash != body["candidate_sha256"] or encode(reports) != encode(expected_reports):
        raise Invalid("artifact does not match replayed compiler pass lineage")
    return candidate, baseline


def run(artifact, value):
    candidate, baseline = compile_plan(artifact)
    return run_workflow(candidate, baseline, value)


def prepare_artifact(artifact, *, expected_sha256=None, trace=None):
    """Verify once and create a reusable runner for an immutable plan snapshot."""
    candidate, baseline = compile_plan(artifact, expected_sha256=expected_sha256, trace=trace)
    return prepare_plan(candidate, baseline)


def prepare_plan(candidate, baseline):
    """Bind the verified candidate and its declared fallback."""
    runner = prepare(candidate)
    return with_fallback(runner, prepare(baseline)) if candidate.fallback == "baseline_once" else runner
