"""Measure a strict decoder optimization on a fresh public webhook sample."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess

from distillanything import codec
from distillanything.codec import Invalid, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from experiments.unicode_nfc import beacon
from experiments.webhook_baselines import _extract, fused_fixed_path
from experiments.webhook_benchmark import (
    DEV_ARCHIVE, DEV_COUNT, DEV_SEED, HOLDOUT_ARCHIVE, HOLDOUT_COUNT, WORKFLOW,
    _edge_checks, _host, _measure, _metadata, _sample_exact,
)

PREVIOUS_COMMIT = "75444e8"
FRESH_ARCHIVE = "2025-05-05-14.json.gz"
FRESH_COUNT = 256


def compare(directory, freeze):
    optimized_hash = sha256(Path(codec.__file__).read_bytes()).hexdigest()
    if optimized_hash != freeze["codec_sha256"]:
        raise ValueError("current codec differs from the frozen candidate")
    if sha256(Path(__file__).read_bytes()).hexdigest() != freeze["runner_sha256"]:
        raise ValueError("comparison runner differs from the frozen source")
    previous_bytes = subprocess.check_output(
        ["git", "show", f"{PREVIOUS_COMMIT}:distillanything/codec.py"],
    )
    if sha256(previous_bytes).hexdigest() != freeze["previous_codec_sha256"]:
        raise ValueError("prior codec differs from the frozen control")
    previous = {"__name__": "previous_codec"}
    # Load the exact reviewed predecessor rather than reconstructing its parser.
    exec(compile(previous_bytes, "previous_codec.py", "exec"), previous)
    previous["Invalid"] = Invalid
    artifact = compile_workflow(parse(WORKFLOW))
    runners = {
        "previous_codec_fixed_path": lambda text: _extract(text, previous["decode"]),
        "optimized_codec_fixed_path": lambda text: _extract(text, codec.decode),
        "compiled_workflow": prepare_artifact(artifact),
        "frozen_direct_baseline": fused_fixed_path,
    }
    checks = _edge_checks(runners)
    previous_report = load(Path(__file__).resolve().parents[1] / "results/webhook/holdout.json")
    development = _sample_exact(DEV_COUNT, directory / DEV_ARCHIVE, DEV_SEED)
    excluded = {case.repo for case in development.cases}
    old_holdout = _sample_exact(HOLDOUT_COUNT, directory / HOLDOUT_ARCHIVE,
                                previous_report["beacon"]["randomness"], exclude=excluded)
    if _metadata(old_holdout) != previous_report["holdout"]:
        raise ValueError("original holdout selection cannot be reproduced")
    excluded.update(case.repo for case in old_holdout.cases)
    pulse = beacon(freeze["round"])
    fresh = _sample_exact(FRESH_COUNT, directory / FRESH_ARCHIVE, pulse["randomness"], exclude=excluded)
    return {"version": 1, "host": _host(), "archive": FRESH_ARCHIVE, "holdout": _metadata(fresh),
            "beacon": pulse, "benchmarked_codec": optimized_hash, "previous_codec": freeze["previous_codec_sha256"],
            "prior_clusters_excluded": len(excluded), "contract_cases": checks, "arms": _measure(fresh.cases, runners)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("freeze", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, compare(args.archive_directory, load(args.freeze)))
