"""Generate and evaluate three public synthetic fixtures without provider access."""
import argparse
import json
import re
from pathlib import Path

from distillanything.codec import digest, write_new
from distillanything.compiler import compile_workflow
from distillanything.evaluate import evaluate
from distillanything.ir import parse
from distillanything.runtime import Outcome, capture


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory for benchmark evidence")
    parser.add_argument("--repeats", type=int, default=11)
    args = parser.parse_args()
    args.directory.mkdir(parents=True)
    index = {}
    for name, keys in FAMILIES.items():
        suite = make_suite(name)
        source = workflow(name, keys)
        seed = suite["cases"][0]["input"]
        trace = capture(source, seed)
        artifact = compile_workflow(source, trace)
        direct = (lambda value: direct_json(value, keys)) if keys else direct_text
        report = evaluate(artifact, suite, trace=trace, direct=direct, repeats=args.repeats)
        path = args.directory / name
        path.mkdir()
        for label, payload in (("workflow", source.document()), ("input", seed),
                               ("trace", trace), ("artifact", artifact), ("suite", suite), ("report", report)):
            write_new(path / f"{label}.json", payload)
        index[name] = {"report_sha256": digest(report), "decision": report["decision"],
                       "suite_sha256": report["suite_sha256"], "splits": report["splits"],
                       "timing_comparisons": report["timing_comparisons"]}
    write_new(args.directory / "index.json", index)
    print(args.directory / "index.json")
    return 1 if any(row["decision"] == "REJECT" for row in index.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
