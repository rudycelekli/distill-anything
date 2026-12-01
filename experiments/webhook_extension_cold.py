"""Measure fresh Python CLI lifecycles for the experimental webhook extension."""
import json
import sys
from dataclasses import asdict


NATIVE = "in_process_rust"
SIZES = (1, 32, 128, 256)
ROUNDS = 21


def _outcome_bytes(outcome):
    return (json.dumps(asdict(outcome), sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


def _child(arm, artifact_json):
    if arm == NATIVE:
        from distill_webhook_native import extract

        from distillanything.codec import decode
        from distillanything.compiler import prepare_artifact
        from distillanything.runtime import Outcome

        fallback = prepare_artifact(decode(artifact_json))

        def process(wire):
            result = extract(wire)
            return fallback(wire.decode("utf-8")) if result is None else Outcome("ok", result)
    else:
        from experiments.webhook_baselines import BASELINES

        baseline = BASELINES[arm]

        def process(wire):
            return baseline(wire.decode("utf-8"))

    for raw in sys.stdin.buffer:
        sys.stdout.buffer.write(_outcome_bytes(process(raw.removesuffix(b"\n"))))


def measure(cases, artifact, *, sizes=SIZES, rounds=ROUNDS):
    import subprocess
    from statistics import median
    from time import perf_counter_ns

    from distillanything.codec import encode
    from distillanything.runtime import Outcome
    from experiments.webhook_baselines import BASELINES
    from experiments.webhook_benchmark import _percentile95

    arms = (*BASELINES, NATIVE)
    command = [sys.executable, "-m", "experiments.webhook_extension_cold", "--child"]
    artifact_json = encode(artifact).decode("ascii")
    results = {}
    for size in sizes:
        samples = {name: [] for name in arms}
        for index in range(rounds):
            offset = (index * size) % len(cases)
            batch = [cases[(offset + row) % len(cases)] for row in range(size)]
            wire = b"".join(case.raw.encode("utf-8") + b"\n" for case in batch)
            expected = b"".join(_outcome_bytes(Outcome("ok", case.expected)) for case in batch)
            rotation = index % len(arms)
            for arm in arms[rotation:] + arms[:rotation]:
                start = perf_counter_ns()
                completed = subprocess.run(command + [arm, artifact_json], input=wire, capture_output=True, timeout=30)
                elapsed = perf_counter_ns() - start
                if completed.returncode or completed.stderr or completed.stdout != expected:
                    raise ValueError(f"{arm} failed exact output verification at size {size}, round {index + 1}")
                samples[arm].append(elapsed)
        timing = {arm: {"wall_ns": values, "median_wall_ns": median(values), "p95_wall_ns": _percentile95(values)}
                  for arm, values in samples.items()}
        fastest = min(BASELINES, key=lambda arm: timing[arm]["p95_wall_ns"])
        results[str(size)] = {"arms": timing, "lowest_p95_direct": fastest,
                              "matched_attempts_per_arm": size * rounds}
    return results


def run(directory):
    from importlib import import_module
    from importlib.metadata import version

    from distill_webhook_native import extract

    from distillanything.codec import digest, load
    from distillanything.compiler import compile_workflow
    from distillanything.ir import parse
    from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _sample_exact
    from experiments.webhook_extension_holdout import HOLDOUT_ARCHIVE, ROOT, _file_sha256, _prior_clusters

    reference = load(ROOT / "results/webhook/extension-holdout.json")
    selected = _sample_exact(reference["holdout"]["selected"], directory / HOLDOUT_ARCHIVE,
                             reference["beacon"]["randomness"], exclude=_prior_clusters(directory))
    if _metadata(selected) != reference["holdout"]:
        raise ValueError("replay did not recover the published extension holdout")
    artifact = compile_workflow(parse(WORKFLOW))
    if artifact["sha256"] != reference["artifact_sha256"]:
        raise ValueError("replay did not recover the published fallback artifact")
    extension_sha = _file_sha256(import_module(extract.__module__).__file__)
    return {
        "version": 1, "scope": "fresh Python process with stdin and stdout per batch",
        "host": _host(), "rounds": ROUNDS, "holdout": reference["holdout"],
        "reference_report_sha256": digest(reference),
        "artifact_sha256": artifact["sha256"],
        "extension_version": version("distill-webhook-native"),
        "extension_sha256": extension_sha, "matches_warm_extension_binary": extension_sha == reference["extension_sha256"],
        "runner_sha256": _file_sha256(__file__),
        "batch_sizes": measure(selected.cases, artifact),
    }


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        _child(*sys.argv[2:])
    else:
        import argparse
        from pathlib import Path

        from distillanything.codec import write_new

        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("archive_directory", type=Path)
        parser.add_argument("output", type=Path)
        args = parser.parse_args()
        write_new(args.output, run(args.archive_directory))
