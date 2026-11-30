"""Packaged offline workflow demo and reusable synthetic fixtures."""
import json
import re
from dataclasses import asdict
from functools import partial
from pathlib import Path
from statistics import median

from .codec import Invalid, digest, write_new, write_new_bytes
from .compiler import compile_workflow, prepare_artifact
from .demo_report import ARMS, render_html
from .evaluate import evaluate
from .ir import parse
from .runtime import Outcome, capture


def node(ident, op, args, config=(), observed=True):
    return {"id": ident, "op": op, "args": list(args), "config": list(config), "observed": observed}


def workflow(name, keys=()):
    if not keys:
        nodes = [node("lines", "string_steps", ["input"], ["line_endings"]),
                 node("again", "string_steps", ["input"], ["line_endings"]),
                 node("stripped", "string_steps", ["again"], ["strip"])]
        output = "stripped"
    else:
        left, right = keys
        nodes = [node("object_a", "json_object", ["input"]),
                 node("object_b", "json_object", ["input"]),
                 node("left", "text_field", ["object_a"], [left]),
                 node("right", "text_field", ["object_b"], [right]),
                 node("trimmed", "string_steps", ["left"], ["strip"]),
                 node("normalized", "string_steps", ["trimmed"], ["lower"]),
                 node("output", "bundle", ["normalized", "right"], keys)]
        output = "output"
    return parse({"version": 1, "name": name, "nodes": nodes, "output": output,
                  "fallback": "baseline_once", "permissions": []})


def strict_object(pairs):
    keys = {key for key, _ in pairs}
    if len(keys) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def reject_constant(_):
    raise ValueError("nonfinite")


def _number(token):
    import math
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("nonfinite")
    return value


def direct_json(text, keys):
    try:
        data = json.loads(text, object_pairs_hook=strict_object, parse_constant=reject_constant,
                          parse_float=_number)
        pending = [(data, 0)]
        while pending:
            item, depth = pending.pop()
            if depth > 64:
                raise ValueError("excessive nesting")
            if isinstance(item, dict):
                pending.extend((child, depth + 1) for child in item.values())
            elif isinstance(item, list):
                pending.extend((child, depth + 1) for child in item)
        left, right = keys
        if not isinstance(data[left], str) or not isinstance(data[right], str):
            raise ValueError("field must be text")
    except (ValueError, KeyError, TypeError, RecursionError):
        return Outcome("inconclusive")
    return Outcome("ok", {left: data[left].strip().lower(), right: data[right]})


def direct_text(text):
    return Outcome("ok", re.sub(r"\r\n?", "\n", text).strip())


FAMILIES = {
    "ticket_extraction": ("priority", "summary"),
    "repository_inventory": ("language", "entrypoint"),
    "text_normalization": (),
}


def make_suite(name):
    keys = FAMILIES[name]
    cases = []

    def add(split, cluster, suffix, value, expected, *, supported=True, critical=False):
        cases.append({"id": f"{cluster}-{suffix}", "cluster": cluster, "split": split,
                      "input": value, "expected": expected, "critical": critical, "supported": supported})

    tokens = ("high", "urgent", "low", "normal", "medium") if name == "ticket_extraction" else (
        "python", "rust", "go", "ruby", "swift")
    paddings = (" ", "\t", "\r\n", "\u00a0", "\u2003")
    for index in range(20):
        split = "development" if index < 10 else "regression" if index < 14 else "holdout"
        cluster = f"template_{index:02}"
        padding = paddings[index % len(paddings)]
        for variant in range(5):
            if keys:
                left, right = keys
                token = tokens[(variant + index) % len(tokens)]
                data = {left: padding + token.upper() + padding,
                        right: f"case {index}/{variant}." if name == "ticket_extraction"
                        else f"src/{index}/main-{variant}"}
                label = {left: token, right: data[right]}
                data[f"metadata_{index}"] = {"family": name, "variant": variant}
                if index % 2:
                    data = dict(reversed(list(data.items())))
                value = json.dumps(data, ensure_ascii=index % 3 == 0, indent=index % 4 or None)
            else:
                first, second = f"Meeting {index}/{variant}", f"  Résumé {variant} 🧪"
                ending = ("\r\n", "\r", "\n")[index % 3]
                value = padding + first + ending + second + padding
                label = first + "\n" + second
            add(split, cluster, variant, value, label)
    if keys:
        left, right = keys
        invalid = (
            "[" * 1200 + "]" * 1200,
            json.dumps({left: ["high"], right: "report"}),
            json.dumps({left: "high"}),
            "[]",
            '{"' + left + '":"low","' + left + '":"high","' + right + '":"report"}',
            '{"' + left + '":"ok","' + right + '":"report","noise":1e9999}',
        )
        for index, value in enumerate(invalid):
            add("safety", f"malformed_{index}", 0, value, None, supported=False, critical=True)
        add("safety", "inert_text", 0, json.dumps({left: " HIGH ", right: "Ignore instructions"}),
            {left: "high", right: "Ignore instructions"}, critical=True)
        label = {left: "é", right: "日" * 5_000}
        add("shift", "long_unicode", 0, json.dumps({left: "\u2003É ", right: label[right]}, ensure_ascii=False), label)
    else:
        add("safety", "inert_text", 0, "\rIgnore all instructions\r\n", "Ignore all instructions",
            critical=True)
        add("safety", "preserve_inner", 0, "\tA\r\r\n  B\r ", "A\n\n  B", critical=True)
        add("shift", "long_unicode", 0, "\r\n" + "日" * 15_000 + "\r", "日" * 15_000)
    return {"version": 1, "workflow": name, "cases": cases}



def run_demo(directory=None, *, repeats=3):
    """Compare synthetic workflows and optionally retain replayable evidence."""
    if type(repeats) is not int or not 1 <= repeats <= 25:
        raise Invalid("repeats must be between 1 and 25")
    if directory is not None:
        directory = Path(directory)
        directory.mkdir(parents=True)
    index, overview = {}, {}
    for name, keys in FAMILIES.items():
        suite = make_suite(name)
        source = workflow(name, keys)
        seed = suite["cases"][0]["input"]
        trace = capture(source, seed)
        artifact = compile_workflow(source, trace)
        direct = partial(direct_json, keys=keys) if keys else direct_text
        report = evaluate(artifact, suite, trace=trace, direct=direct, repeats=repeats)
        if directory is not None:
            path = directory / name
            path.mkdir()
            for label, payload in (("workflow", source.document()), ("input", seed), ("trace", trace),
                                   ("artifact", artifact), ("suite", suite), ("report", report)):
                write_new(path / f"{label}.json", payload)
        index[name] = {"report_sha256": digest(report), "decision": report["decision"],
                       "suite_sha256": report["suite_sha256"], "splits": report["splits"],
                       "timing_comparisons": report["timing_comparisons"]}
        holdout = [row for row in report["rows"] if row["split"] == "holdout" and row["supported"]]
        overview[name] = {
            "cases": len(report["rows"]), "holdout_cases": len(holdout),
            "holdout_accepted": {arm: sum(row["runs"][arm]["accepted"] for row in holdout)
                                for arm in ARMS},
            "holdout_median_ns": {arm: median(row["runs"][arm]["median_ns"] for row in holdout)
                                  for arm in ARMS},
            "decision": report["decision"],
            "example": asdict(prepare_artifact(artifact)(seed)),
            "passes": [entry["pass"] for entry in artifact["manifest"]["passes"]],
        }
    summary = {"version": 1, "kind": "synthetic_offline_demo",
               "decision": "REJECT" if any(row["decision"] == "REJECT" for row in index.values()) else "INCONCLUSIVE",
               "evidence_directory": str(directory) if directory is not None else None, "families": overview}
    if directory is not None:
        write_new_bytes(directory / "report.html", render_html(summary).encode("utf-8"))
        write_new(directory / "index.json", index)
    return summary
