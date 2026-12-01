"""Author a JSON-to-record workflow and replay caller-supplied examples."""
import json
from importlib.resources import files

from .batch import _evaluate_raw, _input_lines
from .catalog import export_workflow
from .codec import MAX_DOCUMENT, Invalid, encode
from .compiler import compile_workflow, prepare_artifact
from .evaluate import validate_suite
from .ir import (
    MAX_ARGUMENT_LENGTH, MAX_NODES, MAX_POINTERS, MAX_STEPS, STEPS, Node, Workflow, WorkflowValidationError,
    parse, pointer_tokens,
)
from .runtime import TEXT_STEPS, Outcome, _json_object, _json_pointer_value, _resolve_pointer, check_input, execute


_FIELD_TYPES = {"text": ("json_text_at", str), "integer": ("json_integer_at", int),
                "boolean": ("json_boolean_at", bool)}
_SELECTOR_TYPES = {python_type: kind for kind, (_, python_type) in _FIELD_TYPES.items()}
MAX_INSPECTED_FIELDS = 1_000
MAX_WEBHOOK_EXAMPLES = 2_000


def webhook_template():
    """Return the formatted source of the packaged webhook template."""
    return files("distillanything").joinpath("webhook-template.json").read_bytes()


def _member_path(parent, key):
    return f"{parent}/" + key.replace("~", "~0").replace("/", "~1")


def _spec_fields(value, path, required, optional=()):
    if type(value) is not dict or any(type(key) is not str for key in value):
        raise WorkflowValidationError("expected an object with string keys", path)
    required = set(required)
    missing = required - value.keys()
    if missing:
        raise WorkflowValidationError("required member is missing", _member_path(path, min(missing)))
    extra = value.keys() - required - set(optional)
    if extra:
        raise WorkflowValidationError("unexpected member", _member_path(path, min(extra)))


def _selector_paths(selector, path):
    primary = selector["pointer"]
    aliases = selector.get("aliases", [])
    if "aliases" in selector and (type(aliases) is not list or not 1 <= len(aliases) < MAX_POINTERS):
        raise WorkflowValidationError(f"aliases must list 1 to {MAX_POINTERS - 1} JSON Pointers", path + "/aliases")
    paths = (primary, *aliases)
    seen = set()
    for index, pointer in enumerate(paths):
        location = path + ("/pointer" if index == 0 else f"/aliases/{index - 1}")
        if type(pointer) is not str or len(pointer) > MAX_ARGUMENT_LENGTH:
            raise WorkflowValidationError("invalid JSON Pointer", location)
        try:
            pointer_tokens(pointer)
        except Invalid as exc:
            raise WorkflowValidationError(f"invalid JSON Pointer ({exc})", location) from exc
        if pointer in seen:
            raise WorkflowValidationError("duplicate JSON Pointer", location)
        seen.add(pointer)
    return paths


def _walk_fields(value, pointer):
    if len(pointer) > MAX_ARGUMENT_LENGTH:
        return
    kind = type(value)
    if kind is dict:
        for key in sorted(value):
            yield from _walk_fields(value[key], _member_path(pointer, key))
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


def draft_webhook(text, selections):
    """Start a spec from explicit field selections, leaving the expected output blank."""
    check_input(text)
    payload = _json_object(text)
    if not 1 <= len(selections) <= MAX_NODES - 2:
        raise WorkflowValidationError(f"choose 1 to {MAX_NODES - 2} fields", "/fields")
    mapping = {}
    for key, pointer in selections:
        path = _member_path("/fields", key)
        if key in mapping:
            raise WorkflowValidationError("duplicate output field", path)
        selector = {"pointer": pointer, "steps": []}
        _selector_paths(selector, path)
        try:
            value = _json_pointer_value(payload, pointer_tokens(pointer), expected_type=None)
        except Invalid as exc:
            raise WorkflowValidationError(str(exc), path + "/pointer") from exc
        kind = _SELECTOR_TYPES.get(type(value))
        if kind is None:
            raise WorkflowValidationError("select a string, integer, or boolean value", path + "/pointer")
        mapping[key] = {**selector, "type": kind}
    spec = {"version": 1, "name": "custom_webhook", "fields": mapping,
            "examples": [{"id": "sample", "input": payload, "expected": {}}]}
    _parse_spec(spec)
    result = (json.dumps(spec, ensure_ascii=True, indent=2) + "\n").encode("ascii")
    if len(result) > MAX_DOCUMENT:
        raise Invalid("webhook draft exceeds the document byte limit")
    return result


def _workflow(name, mapping):
    if type(mapping) is not dict or not 1 <= len(mapping) <= MAX_NODES - 2:
        raise WorkflowValidationError("fields must map one or more output keys to selectors", "/fields")
    if any(type(key) is not str for key in mapping):
        raise WorkflowValidationError("output keys must be strings", "/fields")
    nodes = [Node("source", "json_object", ("input",), ())]
    outputs = []
    for index, (key, selector) in enumerate(sorted(mapping.items())):
        if not 1 <= len(key) <= MAX_ARGUMENT_LENGTH:
            raise WorkflowValidationError("output key length is outside the workflow limit", "/fields")
        path = _member_path("/fields", key)
        _spec_fields(selector, path, ("pointer", "steps"), ("type", "default", "aliases"))
        paths = _selector_paths(selector, path)
        steps = selector["steps"]
        kind = selector.get("type", "text")
        if type(kind) is not str or kind not in _FIELD_TYPES:
            raise WorkflowValidationError("unsupported selector type", path + "/type")
        op, expected_type = _FIELD_TYPES[kind]
        if type(steps) is not list or len(steps) > MAX_STEPS:
            raise WorkflowValidationError("invalid normalization steps", path + "/steps")
        for step_index, step in enumerate(steps):
            if type(step) is not str or step not in STEPS:
                raise WorkflowValidationError("unsupported normalization step", f"{path}/steps/{step_index}")
        if kind != "text" and steps:
            raise WorkflowValidationError("normalization steps require a text selector", path + "/steps")
        output = f"field_{index}"
        config = paths
        literal = None
        if "default" in selector:
            default = selector["default"]
            if type(default) is not expected_type:
                raise WorkflowValidationError(f"invalid {kind} default", path + "/default")
            try:
                literal = default if kind == "text" else encode(default).decode("ascii")
            except Invalid as exc:
                raise WorkflowValidationError(f"invalid {kind} default", path + "/default") from exc
            if len(literal) > MAX_ARGUMENT_LENGTH:
                raise WorkflowValidationError(f"invalid {kind} default", path + "/default")
        if len(paths) > 1:
            op += "_first"
            config = ("default", literal, *paths) if literal is not None else ("required", "", *paths)
        elif literal is not None:
            config += (literal,)
        nodes.append(Node(output, op, ("source",), config))
        if steps:
            normalized = f"normalized_{index}"
            nodes.append(Node(normalized, "string_steps", (output,), tuple(steps)))
            output = normalized
        outputs.append(output)
    if len(nodes) + 1 > MAX_NODES:
        raise WorkflowValidationError("field mappings and normalizations exceed the workflow operation budget", "/fields")
    nodes.append(Node("result", "bundle", tuple(outputs), tuple(sorted(mapping))))
    return parse(Workflow(name, tuple(nodes), "result", "none").document())


def _record_shadowed_paths(payload, paths, expected_type, steps, selected, field):
    index, winning_value = selected
    for step in steps:
        winning_value = step(winning_value)
    for offset in range(index + 1, len(paths)):
        try:
            found, alternate = _resolve_pointer(payload, (paths[offset],), expected_type=expected_type)
        except Invalid:
            field["shadowed_incompatible_by_path"][offset] += 1
            continue
        if found is not None:
            for step in steps:
                alternate = step(alternate)
            if alternate != winning_value:
                field["conflicting_by_path"][offset] += 1


def profile_webhook(spec, source, *, alias_conflicts=False):
    """Count selector outcomes over raw input lines without recording values."""
    workflow = _parse_spec(spec)
    counts = {key: dict.fromkeys(("matched", "defaulted", "missing", "incompatible"), 0)
              for key in sorted(spec["fields"])}
    selectors = []
    for key in counts:
        selector = spec["fields"][key]
        expected_type = _FIELD_TYPES[selector.get("type", "text")][1]
        paths = (selector["pointer"], *selector.get("aliases", ()))
        if len(paths) > 1:
            counts[key]["matched_by_path"] = [0] * len(paths)
            if alias_conflicts:
                counts[key]["conflicting_by_path"] = [0] * len(paths)
                counts[key]["shadowed_incompatible_by_path"] = [0] * len(paths)
        steps = tuple(TEXT_STEPS[step] for step in selector["steps"]) if alias_conflicts else ()
        selectors.append((counts[key], tuple(map(pointer_tokens, paths)), expected_type, "default" in selector, steps))
    report = {"version": 1, "workflow": workflow.name, "scope": "unlabeled selector coverage",
              "rows": 0, "invalid_inputs": 0, "ready": 0, "blocked": 0, "fields": counts}

    def check_row(text):
        try:
            payload = _json_object(text)
        except Invalid:
            return Outcome("inconclusive")
        ready = True
        for field, paths, expected_type, has_default, steps in selectors:
            try:
                index, value = _resolve_pointer(payload, paths, expected_type=expected_type)
            except Invalid:
                field["incompatible"] += 1
                ready = False
            else:
                if index is not None:
                    field["matched"] += 1
                    if "matched_by_path" in field:
                        field["matched_by_path"][index] += 1
                        if alias_conflicts and index + 1 < len(paths):
                            _record_shadowed_paths(payload, paths, expected_type, steps, (index, value), field)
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
        raise WorkflowValidationError("examples must be a list of 1 to 2000 labeled cases", "/examples")
    rows = []
    ids = set()
    types = {key: _FIELD_TYPES[selector.get("type", "text")][1] for key, selector in mapping.items()}
    for index, example in enumerate(examples):
        path = f"/examples/{index}"
        _spec_fields(example, path, ("id", "input", "expected"))
        ident, payload, expected = example["id"], example["input"], example["expected"]
        if type(ident) is not str or not 1 <= len(ident) <= 96:
            raise WorkflowValidationError("case ID must be a string of 1 to 96 characters", path + "/id")
        if ident in ids:
            raise WorkflowValidationError("duplicate case ID", path + "/id")
        ids.add(ident)
        if type(payload) not in (dict, str):
            raise WorkflowValidationError("example input must be a JSON object or raw JSON text", path + "/input")
        if expected is not None:
            if type(expected) is not dict or expected.keys() != mapping.keys():
                raise WorkflowValidationError("expected must contain the mapped output keys, or be null",
                                              path + "/expected")
            for key in types:
                if type(expected[key]) is not types[key]:
                    raise WorkflowValidationError("expected output values must have their declared types",
                                                  _member_path(path + "/expected", key))
        try:
            value = payload if type(payload) is str else json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            check_input(value)
        except (TypeError, ValueError, RecursionError) as exc:
            raise WorkflowValidationError("example input must be valid UTF-8 text within the byte budget",
                                          path + "/input") from exc
        rows.append({"id": ident, "cluster": ident, "split": "development", "input": value,
                     "expected": expected, "critical": False, "supported": expected is not None})
    if not any(row["supported"] for row in rows):
        raise WorkflowValidationError("provide at least one example with a successful expected output", "/examples")
    suite = {"version": 1, "workflow": workflow.name, "cases": rows}
    validate_suite(suite, workflow.name)
    try:
        encode(suite, limit=MAX_DOCUMENT - 1)
    except Invalid as exc:
        raise WorkflowValidationError(str(exc), "/examples") from exc
    return suite


def _parse_spec(spec):
    _spec_fields(spec, "", ("version", "name", "fields", "examples"))
    if type(spec["version"]) is not int or spec["version"] != 1:
        raise WorkflowValidationError("unsupported webhook scaffold version", "/version")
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
