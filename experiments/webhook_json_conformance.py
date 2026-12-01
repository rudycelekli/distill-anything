"""Replay pinned JSONTestSuite cases through the webhook adapter and controls."""
import argparse
from collections import Counter
from importlib import import_module
from pathlib import Path

from distillanything.codec import MAX_INPUT, digest, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome, run_workflow
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host
from experiments.webhook_extension_holdout import _file_sha256

REPOSITORY = "https://github.com/nst/JSONTestSuite"
REVISION = "1ef36fa01286573e846ac449e8683f8833c5b26a"
FIXTURES_SHA256 = "534344e6ad42708518ae41a1ccc3955b38140e00d3b4b3c6919939ce4054c894"
DUPLICATE_KEYS = {"y_object_duplicated_key.json", "y_object_duplicated_key_and_value.json"}
PREFIX = b'{"payload":{"pull_request":{"base":{"ref":" MAIN "}}},"extra":'


def run(directory):
    from distill_webhook_native import extract

    files = sorted(directory.glob("*.json"), key=lambda path: path.name)
    if digest([[path.name, _file_sha256(path)] for path in files]) != FIXTURES_SHA256:
        raise ValueError("fixture filenames or contents differ from the pinned corpus")
    workflow = parse(WORKFLOW)
    artifact = compile_workflow(workflow)
    compiled = prepare_artifact(artifact)
    matched = Counter()
    classes = Counter()
    native_paths = Counter()
    for path in files:
        if path.name.startswith("i_"):
            classes["indeterminate"] += 1
            continue
        wire = PREFIX + path.read_bytes() + b"}"
        try:
            text = wire.decode("utf-8")
        except UnicodeError:
            classes["invalid_utf8"] += 1
            if extract(wire) is not None:
                raise ValueError(f"native accepted non-UTF-8 fixture {path.name}")
            native_paths["invalid_utf8_deferrals"] += 1
            continue
        if len(wire) > MAX_INPUT:
            category = "input_limit_refusal"
        elif path.name in DUPLICATE_KEYS:
            category = "duplicate_key_refusal"
        elif path.name.startswith("n_"):
            category = "grammar_refusal"
        elif path.name.startswith("y_"):
            category = "accepted"
        else:
            raise ValueError("unknown fixture classification")
        classes[category] += 1
        expected = ("ok", "main") if category == "accepted" else ("inconclusive", None)
        candidate = compiled(text)
        value = extract(wire)
        if value is None:
            native_paths["fallback"] += 1
            native = compiled(text)
        else:
            native_paths["extraction"] += 1
            native = Outcome("ok", value)
        results = {**{name: call(text) for name, call in BASELINES.items()},
                   "original": run_workflow(workflow, workflow, text),
                   "compiled": candidate, "native_with_fallback": native}
        for name, result in results.items():
            if (result.status, result.value) != expected or result != candidate:
                raise ValueError(f"{name} disagreed on {path.name}")
            matched[name] += 1
    return {"version": 1, "scope": "externally labeled public JSON grammar and webhook policy diagnostic",
            "host": _host(),
            "source": {"repository": REPOSITORY, "revision": REVISION, "fixtures_sha256": FIXTURES_SHA256},
            "fixture_count": len(files), "classification": dict(classes), "matched_outcomes": dict(matched),
            "native_paths": dict(native_paths), "artifact_sha256": artifact["sha256"],
            "extension_sha256": _file_sha256(import_module(extract.__module__).__file__),
            "runner_sha256": _file_sha256(__file__),
            "direct_controls_sha256": _file_sha256(import_module("experiments.webhook_baselines").__file__),
            "codec_sha256": _file_sha256(import_module("distillanything.codec").__file__)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path, help="test_parsing directory from the pinned JSONTestSuite revision")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.fixtures))
