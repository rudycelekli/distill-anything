"""Measure one-batch worker lifecycles on the pinned public webhook replay."""
import argparse
from hashlib import file_digest
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from distillanything.codec import MAX_REPORT, digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _percentile95, _sample_exact
from experiments.webhook_native import ARCHIVE, COUNT, ROOT, Worker, _excluded


SIZES = (1, 32, 128, 256)
ROUNDS = 21


def _file_sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _native_once(binary, fallback, inputs):
    start = perf_counter_ns()
    worker = Worker(binary, fallback)
    clean = False
    try:
        outcomes, deferrals = worker.batch(inputs)
        clean = True
    finally:
        worker.close(clean)
    return outcomes, perf_counter_ns() - start, worker.setup_ns, deferrals


def measure(cases, binary, fallback, *, sizes=SIZES, rounds=ROUNDS):
    """Time each arm on identical batches, then compare full structured outcomes."""
    measurements = {}
    native = "native_lifecycle"
    arms = (*BASELINES, native)
    for size in sizes:
        elapsed = {name: [] for name in arms}
        setup, deferrals = [], []
        for index in range(rounds):
            offset = (index * size) % len(cases)
            batch = [cases[(offset + row) % len(cases)] for row in range(size)]
            inputs = [case.raw for case in batch]
            expected = [Outcome("ok", case.expected) for case in batch]
            position = index % len(arms)
            for name in arms[position:] + arms[:position]:
                if name == native:
                    outcomes, wall_ns, setup_ns, deferred = _native_once(binary, fallback, inputs)
                    setup.append(setup_ns)
                    deferrals.append(deferred)
                else:
                    baseline = BASELINES[name]
                    start = perf_counter_ns()
                    outcomes = [baseline(text) for text in inputs]
                    wall_ns = perf_counter_ns() - start
                if outcomes != expected:
                    raise ValueError(f"{name} disagreed with expected outcomes at size {size}, round {index + 1}")
                elapsed[name].append(wall_ns)
        timings = {name: {"wall_ns": samples, "median_wall_ns": median(samples),
                          "p95_wall_ns": _percentile95(samples)} for name, samples in elapsed.items()}
        fastest = min(BASELINES, key=lambda arm: timings[arm]["p95_wall_ns"])
        measurements[str(size)] = {"arms": timings, "lowest_p95_direct": fastest, "matched_attempts_per_arm": size * rounds,
                                   "native_setup_ns": setup, "native_deferrals": deferrals}
    return measurements


def run(directory, binary):
    reference = load(ROOT / "results/webhook/native-holdout.json", limit=MAX_REPORT)
    selected = _sample_exact(COUNT, directory / ARCHIVE, reference["beacon"]["randomness"],
                             exclude=_excluded(directory))
    if _metadata(selected) != reference["holdout"]:
        raise ValueError("public replay differs from the published holdout commitment")
    artifact = compile_workflow(parse(WORKFLOW))
    build_inputs = (
        "experiments/native-webhook/Cargo.toml", "experiments/native-webhook/Cargo.lock",
        "experiments/native-webhook/src/parser.rs", "experiments/native-webhook/src/main.rs",
    )
    binary = binary.resolve(strict=True)
    return {
        "version": 1, "scope": "one worker lifecycle per batch in an initialized Python host",
        "host": _host(), "rounds": ROUNDS, "archive": ARCHIVE, "holdout": reference["holdout"],
        "reference_report_sha256": digest(reference), "artifact_sha256": artifact["sha256"],
        "worker_sha256": _file_sha256(binary),
        "worker_build_inputs": {path: _file_sha256(ROOT / path) for path in build_inputs},
        "benchmark_inputs": {path: _file_sha256(ROOT / path) for path in (
            "experiments/webhook_cold_start.py", "experiments/webhook_baselines.py",
            "distillanything/runtime.py", "distillanything/codec.py",
        )},
        "batch_sizes": measure(selected.cases, binary, prepare_artifact(artifact)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory, args.binary))
