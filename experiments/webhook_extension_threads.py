"""Measure warm webhook processing with multiple callers in one Python process."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from statistics import median
from threading import Barrier
from time import perf_counter_ns

from distillanything.codec import digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _percentile95, _sample_exact
from experiments.webhook_extension_cpu import NATIVE, _mixed
from experiments.webhook_extension_holdout import HOLDOUT_ARCHIVE, ROOT, _file_sha256, _prior_clusters


THREADS = (1, 2, 4, 8)
ROUNDS = 15


def _shard(start_gate, call, texts):
    observed, calls = [], []
    start_gate.wait(timeout=15)
    for text in texts:
        start = perf_counter_ns()
        value = call(text)
        calls.append(perf_counter_ns() - start)
        observed.append(value)
    return observed, calls


def measure(texts, expected, controls, *, thread_counts=THREADS, rounds=ROUNDS, after_warmup=None):
    """Compare identical shards and retain raw batch and per-call times."""
    names = tuple(controls)
    result = {}
    for count in thread_counts:
        if count > len(texts) or len(texts) != len(expected):
            raise ValueError("expected matching inputs and labels and at least one record per caller")
        shards = tuple(texts[index::count] for index in range(count))
        labels = tuple(expected[index::count] for index in range(count))
        samples = {name: {"batch_wall_ns": [], "row_wall_ns": []} for name in names}
        with ThreadPoolExecutor(max_workers=count) as pool:
            for index in range(rounds + 1):
                offset = index % len(names)
                for name in names[offset:] + names[:offset]:
                    start_gate = Barrier(count + 1)
                    start = perf_counter_ns()
                    jobs = [pool.submit(_shard, start_gate, controls[name], shard) for shard in shards]
                    start_gate.wait(timeout=15)
                    observed = [job.result() for job in jobs]
                    elapsed = perf_counter_ns() - start
                    if any(a != b for (a, _), b in zip(observed, labels, strict=True)):
                        raise ValueError(f"{name} disagrees with labels at {count} callers, round {index}")
                    if index:
                        samples[name]["batch_wall_ns"].append(elapsed)
                        samples[name]["row_wall_ns"].append([ns for _, times in observed for ns in times])
                if index == 0 and after_warmup is not None:
                    after_warmup()
        for arm in samples.values():
            arm["median_batch_wall_ns"] = median(arm["batch_wall_ns"])
            arm["p95_batch_wall_ns"] = _percentile95(arm["batch_wall_ns"])
            arm["p95_per_case_median_wall_ns"] = _percentile95(
                [median(case) for case in zip(*arm["row_wall_ns"], strict=True)])
        result[str(count)] = {"arms": samples, "checked_attempts_per_arm": len(texts) * rounds}
    return result


def run(directory):
    from distill_webhook_native import extract

    reference = load(ROOT / "results/webhook/extension-holdout.json")
    selection = _sample_exact(reference["holdout"]["selected"], directory / HOLDOUT_ARCHIVE,
                              reference["beacon"]["randomness"], exclude=_prior_clusters(directory))
    artifact = compile_workflow(parse(WORKFLOW))
    if _metadata(selection) != reference["holdout"] or artifact["sha256"] != reference["artifact_sha256"]:
        raise ValueError("replay differs from the published sample or artifact")
    fallback = prepare_artifact(artifact)

    def extension(text):
        value = extract(text.encode("utf-8"))
        return fallback(text) if value is None else Outcome("ok", value)

    controls = {**BASELINES, NATIVE: extension}
    texts = [case.raw for case in selection.cases]
    labels = [Outcome("ok", case.expected) for case in selection.cases]
    mixed, mixed_labels = _mixed(texts, labels)
    binary_sha = _file_sha256(import_module(extract.__module__).__file__)
    return {
        "version": 1, "scope": "warm in-process thread pool, exact paired replay",
        "host": _host(), "rounds": ROUNDS, "cases_per_round": len(texts),
        "holdout": reference["holdout"], "reference_report_sha256": digest(reference),
        "artifact_sha256": artifact["sha256"], "extension_sha256": binary_sha,
        "matches_holdout_extension_binary": binary_sha == reference["extension_sha256"],
        "runner_sha256": _file_sha256(__file__),
        "scenarios": {"authentic": measure(texts, labels, controls),
                      "mixed": measure(mixed, mixed_labels, controls)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory))
