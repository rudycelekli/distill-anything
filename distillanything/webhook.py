"""Author a JSON-to-record workflow and replay caller-supplied examples."""
import json
from importlib.resources import files

from .batch import _evaluate_raw, _input_lines
from .catalog import export_workflow
from .codec import MAX_DOCUMENT, Invalid, encode, fields
from .compiler import compile_workflow, prepare_artifact
from .evaluate import validate_suite
from .ir import MAX_ARGUMENT_LENGTH, MAX_NODES, MAX_STEPS, STEPS, Node, Workflow, parse, pointer_tokens
from .runtime import Outcome, _json_object, _json_pointer_value, check_input, execute


_FIELD_TYPES = {"text": ("json_text_at", str), "integer": ("json_integer_at", int),
                "boolean": ("json_boolean_at", bool)}
_SELECTOR_TYPES = {python_type: kind for kind, (_, python_type) in _FIELD_TYPES.items()}
MAX_INSPECTED_FIELDS = 1_000
MAX_WEBHOOK_EXAMPLES = 2_000


def webhook_template():
    """Return the formatted source of the packaged webhook template."""
    return files("distillanything").joinpath("webhook-template.json").read_bytes()


def _walk_fields(value, pointer):
    if len(pointer) > MAX_ARGUMENT_LENGTH:
        return
    kind = type(value)
    if kind is dict:
        for key in sorted(value):
            token = key.replace("~", "~0").replace("/", "~1")
            yield from _walk_fields(value[key], f"{pointer}/{token}")
    elif kind is list:
        for index, child in enumerate(value):
            yield from _walk_fields(child, f"{pointer}/{index}")
    elif kind in _SELECTOR_TYPES:
        yield {"pointer": pointer, "type": _SELECTOR_TYPES[kind]}


def inspect_webhook(text):
    """List supported scalar selectors seen in one sample, without their values."""
    check_input(text)
    payload = _json_object(text)
    found = []
    for field in _walk_fields(payload, ""):
        if len(found) == MAX_INSPECTED_FIELDS:
            return {"version": 1, "fields": found, "truncated": True}
        found.append(field)
    return {"version": 1, "fields": found, "truncated": False}


def _workflow(name, mapping):
    if type(mapping) is not dict or not 1 <= len(mapping) <= MAX_NODES - 2:
        raise Invalid("fields must map one or more output keys to selectors")
    nodes = [Node("source", "json_object", ("input",), ())]
    outputs = []
    for index, (key, selector) in enumerate(sorted(mapping.items())):
        if not 1 <= len(key) <= MAX_ARGUMENT_LENGTH:
            raise Invalid("output key length is outside the workflow limit")
        optional = [option for option in ("type", "default") if type(selector) is dict and option in selector]
        fields(selector, " ".join(("pointer", "steps", *optional)))
        pointer, steps = selector["pointer"], selector["steps"]
        kind = selector.get("type", "text")
        if type(kind) is not str or kind not in _FIELD_TYPES:
            raise Invalid(f"unsupported selector type for output key {key!r}")
        op, expected_type = _FIELD_TYPES[kind]
        if type(pointer) is not str or len(pointer) > MAX_ARGUMENT_LENGTH:
            raise Invalid(f"invalid JSON Pointer for output key {key!r}")
        try:
            pointer_tokens(pointer)
        except Invalid as exc:
            raise Invalid(f"invalid JSON Pointer for output key {key!r}: {exc}") from exc
        if (type(steps) is not list or len(steps) > MAX_STEPS
                or any(type(step) is not str or step not in STEPS for step in steps)):
            raise Invalid(f"invalid normalization steps for output key {key!r}")
        if kind != "text" and steps:
            raise Invalid(f"normalization steps require a text selector for output key {key!r}")
        output = f"field_{index}"
        config = (pointer,)
        if "default" in selector:
            default = selector["default"]
            if type(default) is not expected_type:
                raise Invalid(f"invalid {kind} default for output key {key!r}")
            literal = default if kind == "text" else encode(default).decode("ascii")
            if len(literal) > MAX_ARGUMENT_LENGTH:
                raise Invalid(f"invalid {kind} default for output key {key!r}")
            config += (literal,)
        nodes.append(Node(output, op, ("source",), config))
        if steps:
            normalized = f"normalized_{index}"
            nodes.append(Node(normalized, "string_steps", (output,), tuple(steps)))
            output = normalized
        outputs.append(output)
    if len(nodes) + 1 > MAX_NODES:
        raise Invalid("field mappings and normalizations exceed the workflow operation budget")
    nodes.append(Node("result", "bundle", tuple(outputs), tuple(sorted(mapping))))
    return parse(Workflow(name, tuple(nodes), "result", "none").document())


def profile_webhook(spec, source):
    """Count selector outcomes over raw input lines without recording values."""
    workflow = _parse_spec(spec)
    counts = {key: dict.fromkeys(("matched", "defaulted", "missing", "incompatible"), 0)
              for key in sorted(spec["fields"])}
    selectors = []
    for key in counts:
        selector = spec["fields"][key]
        expected_type = _FIELD_TYPES[selector.get("type", "text")][1]
        selectors.append((counts[key], pointer_tokens(selector["pointer"]), expected_type, "default" in selector))
    missing = object()
    report = {"version": 1, "workflow": workflow.name, "scope": "unlabeled selector coverage",
              "rows": 0, "invalid_inputs": 0, "ready": 0, "blocked": 0, "fields": counts}

    def check_row(text):
        try:
            payload = _json_object(text)
        except Invalid:
            return Outcome("inconclusive")
        ready = True
        for field, tokens, expected_type, has_default in selectors:
            try:
                value = _json_pointer_value(payload, tokens, missing, expected_type=expected_type)
            except Invalid:
                field["incompatible"] += 1
                ready = False
            else:
                if value is not missing:
                    field["matched"] += 1
                elif has_default:
                    field["defaulted"] += 1
                else:
                    field["missing"] += 1
                    ready = False
        report["ready" if ready else "blocked"] += 1
        return Outcome("ok")

    for raw in _input_lines(source):
        report["rows"] += 1
        if _evaluate_raw(raw, check_row).status != "ok":
            report["invalid_inputs"] += 1
    return report, 0 if report["rows"] and report["ready"] == report["rows"] else 3


def _development_suite(workflow, mapping, examples):
    if type(examples) is not list or not 1 <= len(examples) <= MAX_WEBHOOK_EXAMPLES:
        raise Invalid("examples must be a list of 1 to 2000 labeled cases")
    rows = []
    types = {key: _FIELD_TYPES[selector.get("type", "text")][1] for key, selector in mapping.items()}
    for example in examples:
        fields(example, "id input expected")
        ident, payload, expected = example["id"], example["input"], example["expected"]
        if type(payload) not in (dict, str):
            raise Invalid("example input must be a JSON object or raw JSON text")
        if expected is not None and (type(expected) is not dict or expected.keys() != mapping.keys()
                                     or any(type(value) is not types[key] for key, value in expected.items())):
            raise Invalid("expected must contain the mapped output keys with their declared types, or be null")
        value = payload if type(payload) is str else json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        rows.append({"id": ident, "cluster": ident, "split": "development", "input": value,
                     "expected": expected, "critical": False, "supported": expected is not None})
    if not any(row["supported"] for row in rows):
        raise Invalid("provide at least one example with a successful expected output")
    suite = {"version": 1, "workflow": workflow.name, "cases": rows}
    validate_suite(suite, workflow.name)
    encode(suite, limit=MAX_DOCUMENT - 1)
    return suite


def _parse_spec(spec):
    fields(spec, "version name fields examples")
    if type(spec["version"]) is not int or spec["version"] != 1:
        raise Invalid("unsupported webhook scaffold version")
    return _workflow(spec["name"], spec["fields"])


def scaffold_webhook(spec, output_dir=None, *, include_artifact=False):
    """Compile a field mapping and check original and compiled output against each label."""
    workflow = _parse_spec(spec)
    suite = _development_suite(workflow, spec["fields"], spec["examples"])
    artifact = compile_workflow(workflow)
    compiled = prepare_artifact(artifact, expected_sha256=artifact["sha256"])
    checks = []
    for case in suite["cases"]:
        expected_status = "ok" if case["supported"] else "inconclusive"
        expected_value = encode(case["expected"])
        check = {"case": case["id"], "expected_status": expected_status}
        for name, outcome in (("original", execute(workflow, case["input"])),
                              ("compiled", compiled(case["input"]))):
            matched = outcome.status == expected_status and encode(outcome.value) == expected_value
            check[name] = {"status": outcome.status, "matched": matched}
            if not matched and outcome.status == expected_status == "ok":
                check[name]["different_fields"] = [
                    key for key in sorted(spec["fields"])
                    if encode(outcome.value.get(key)) != encode(case["expected"][key])
                ]
        checks.append(check)
    passed = all(row["original"]["matched"] and row["compiled"]["matched"] for row in checks)
    report = {"version": 1, "workflow": workflow.name, "status": "match" if passed else "mismatch",
              "scope": "caller-supplied development examples", "artifact_sha256": artifact["sha256"],
              "checks": checks}
    if passed and output_dir is not None:
        export_workflow(output_dir, workflow, artifact, suite["cases"], report, suite=suite)
    if passed and include_artifact:
        report["artifact"] = artifact
    return report, 0 if passed else 4


def scaffold_summary(report):
    """Summarize checks without including identifiers or digest commitments."""
    checks = report["checks"]
    matched = [row for row in checks if row["original"]["matched"] and row["compiled"]["matched"]]
    return {"version": 1, "scope": report["scope"], "status": report["status"],
            "examples": len(checks), "matched": len(matched),
            "matched_outputs": sum(row["expected_status"] == "ok" for row in matched),
            "matched_refusals": sum(row["expected_status"] == "inconclusive" for row in matched)}
