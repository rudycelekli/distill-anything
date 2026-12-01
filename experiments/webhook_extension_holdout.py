"""Replay the experimental PyO3 extension on a newly sampled public holdout."""
import argparse
from hashlib import file_digest, sha256
from importlib import import_module
from importlib.metadata import version
from pathlib import Path

from distillanything.codec import digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.unicode_nfc import beacon
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _edge_checks, _host, _metadata, _sample_exact
from experiments.webhook_native import ARCHIVE, COUNT, ROOT, ROUNDS, Worker, _excluded, _measure


HOLDOUT_ARCHIVE = "2025-07-07-14.json.gz"
INPUTS = (
    "experiments/webhook_extension_holdout.py", "experiments/webhook_native.py",
    "experiments/webhook_baselines.py", "experiments/webhook_benchmark.py",
    "experiments/webhook_source.py", "experiments/unicode_nfc.py", "distillanything/runtime.py",
    "distillanything/codec.py", "distillanything/ir.py", "distillanything/compiler.py",
    "experiments/native-webhook/Cargo.toml", "experiments/native-webhook/Cargo.lock",
    "experiments/native-webhook/src/main.rs", "experiments/native-webhook/src/parser.rs",
    "experiments/native-webhook-py/Cargo.toml", "experiments/native-webhook-py/Cargo.lock",
    "experiments/native-webhook-py/src/lib.rs",
    "results/webhook/holdout.json", "results/webhook/codec-holdout.json", "results/webhook/native-holdout.json",
)


def _file_sha256(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def identities():
    return {path: _file_sha256(ROOT / path) for path in INPUTS}


def _prior_clusters(directory):
    excluded = _excluded(directory)
    previous = load(ROOT / "results/webhook/native-holdout.json")
    selected = _sample_exact(COUNT, directory / ARCHIVE, previous["beacon"]["randomness"], exclude=excluded)
    if _metadata(selected) != previous["holdout"]:
        raise ValueError("previous native study selection differs from its published commitment")
    excluded.update(case.repo for case in selected.cases)
    return excluded


def run(directory, freeze, binary):
    if (freeze["sources"] != identities() or freeze["archive"] != HOLDOUT_ARCHIVE
            or freeze["records"] != COUNT or freeze["rounds"] != ROUNDS):
        raise ValueError("the study does not match the published protocol")
    pulse = beacon(freeze["round"])
    excluded = _prior_clusters(directory)
    selection = _sample_exact(COUNT, directory / HOLDOUT_ARCHIVE, pulse["randomness"], exclude=excluded)

    from distill_webhook_native import extract

    artifact = compile_workflow(parse(WORKFLOW))
    fallback = prepare_artifact(artifact)

    def extension(text):
        try:
            data = text.encode("utf-8")
        except UnicodeError:
            return fallback(text)
        result = extract(data)
        return fallback(text) if result is None else Outcome("ok", result)

    controls = {**BASELINES, "in_process_rust": extension}
    worker = Worker(binary, fallback)
    success = False
    try:
        edges = _edge_checks({**controls, "worker": lambda text: worker.batch((text,))[0][0]})
        timings = _measure(selection.cases, worker, controls)
        success = True
    finally:
        worker.close(success)
    return {
        "version": 1, "scope": "fresh public repository-disjoint holdout, warm execution",
        "host": _host(), "rounds": ROUNDS, "archive": HOLDOUT_ARCHIVE, "beacon": pulse,
        "holdout": _metadata(selection), "prior_clusters_excluded": len(excluded),
        "protocol_sha256": digest(freeze), "artifact_sha256": artifact["sha256"],
        "extension_version": version("distill-webhook-native"),
        "extension_sha256": _file_sha256(import_module(extract.__module__).__file__),
        "worker_sha256": _file_sha256(binary),
        "worker_setup_ns": worker.setup_ns, "edge_cases": edges,
        "extension_deferrals": sum(extract(case.raw.encode("utf-8")) is None for case in selection.cases),
        "arms": timings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("freeze", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory, load(args.freeze), args.binary))
