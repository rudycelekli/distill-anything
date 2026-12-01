"""Compare warm CPU consumption on a pinned public webhook replay."""
import argparse
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns

from distillanything.codec import digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _percentile95, _sample_exact
from experiments.webhook_extension_holdout import HOLDOUT_ARCHIVE, ROOT, _file_sha256, _prior_clusters


ROUNDS = 21
NATIVE = "in_process_rust"


def measure(texts, expected, controls, *, rounds=ROUNDS):
    """Charge CPU for every attempt and normalize by exact accepted outputs."""
    names = tuple(controls)
    accepted = sum(value.status == "ok" for value in expected)
    if not accepted or len(texts) != len(expected):
        raise ValueError("expected at least one successful label and one label per input")
    samples = {name: {"cpu_ns": [], "wall_ns": []} for name in names}
    for index in range(rounds + 1):
        offset = index % len(names)
        for name in names[offset:] + names[:offset]:
            call = controls[name]
            wall_start, cpu_start = perf_counter_ns(), process_time_ns()
            observed = [call(text) for text in texts]
            cpu_elapsed, wall_elapsed = process_time_ns() - cpu_start, perf_counter_ns() - wall_start
            if observed != expected:
                raise ValueError(f"{name} did not reproduce the expected outcomes in round {index}")
            if index:
                samples[name]["cpu_ns"].append(cpu_elapsed)
                samples[name]["wall_ns"].append(wall_elapsed)
    for result in samples.values():
        result["total_cpu_ns"] = sum(result["cpu_ns"])
        result["cpu_ns_per_accepted"] = str(Fraction(result["total_cpu_ns"], rounds * accepted))
        result["median_wall_ns"] = median(result["wall_ns"])
        result["p95_wall_ns"] = _percentile95(result["wall_ns"])
    return {"attempts_per_arm": rounds * len(texts), "accepted_per_arm": rounds * accepted, "arms": samples}


def _mixed(texts, expected):
    texts, expected = texts.copy(), expected.copy()
    for index in range(0, len(texts), 10):
        if index % 20:
            texts[index] = '{"payload":{"pull_request":{"base":{"ref":"  \\u0130  "}}}}'
            expected[index] = Outcome("ok", "i\u0307")
        else:
            texts[index] = '{"payload":{"pull_request":{"base":{"ref":"main"}}},"noise":{"x":1,"x":2}}'
            expected[index] = Outcome("inconclusive", reason="invalid JSON", fallback=True)
    return texts, expected


def run(directory):
    from distill_webhook_native import extract

    reference = load(ROOT / "results/webhook/extension-holdout.json")
    count = reference["holdout"]["selected"]
    selection = _sample_exact(count, directory / HOLDOUT_ARCHIVE, reference["beacon"]["randomness"],
                              exclude=_prior_clusters(directory))
    artifact = compile_workflow(parse(WORKFLOW))
    if _metadata(selection) != reference["holdout"] or artifact["sha256"] != reference["artifact_sha256"]:
        raise ValueError("replay differs from the published sample or artifact")
    extension_sha256 = _file_sha256(import_module(extract.__module__).__file__)
    fallback = prepare_artifact(artifact)

    def extension(text):
        value = extract(text.encode("utf-8"))
        return fallback(text) if value is None else Outcome("ok", value)

    controls = {**BASELINES, NATIVE: extension}
    texts = [case.raw for case in selection.cases]
    expected = [Outcome("ok", case.expected) for case in selection.cases]
    mixed_texts, mixed_expected = _mixed(texts, expected)
    arms = {"authentic": measure(texts, expected, controls),
            "mixed": measure(mixed_texts, mixed_expected, controls)}
    for result, inputs in zip(arms.values(), (texts, mixed_texts), strict=True):
        result["extension_deferrals_per_round"] = sum(extract(text.encode("utf-8")) is None for text in inputs)
        result["lowest_cpu_direct"] = min(BASELINES, key=lambda name: result["arms"][name]["total_cpu_ns"])
    return {
        "version": 1, "scope": "warm single-process compute usage, with exact output verification",
        "host": _host(), "rounds": ROUNDS, "cases_per_round": count,
        "holdout": reference["holdout"], "reference_report_sha256": digest(reference),
        "artifact_sha256": artifact["sha256"], "extension_sha256": extension_sha256,
        "matches_holdout_extension_binary": extension_sha256 == reference["extension_sha256"],
        "runner_sha256": _file_sha256(__file__), "scenarios": arms,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory))
