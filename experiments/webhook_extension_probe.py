"""Compare the installed experimental PyO3 module with the same Rust worker."""
import argparse
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from distill_webhook_native import extract

from distillanything.codec import write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import fused_fixed_path
from experiments.webhook_benchmark import DEV_ARCHIVE, DEV_COUNT, DEV_SEED, WORKFLOW, _edge_checks, _host, _metadata, _sample_exact
from experiments.webhook_native import Worker, _measure


def compare(archive_directory, binary):
    selected = _sample_exact(DEV_COUNT, archive_directory / DEV_ARCHIVE, DEV_SEED)
    fallback = prepare_artifact(compile_workflow(parse(WORKFLOW)))

    def in_process(text):
        result = extract(text.encode("utf-8"))
        return fallback(text) if result is None else Outcome("ok", result)

    controls = {"direct_python": fused_fixed_path, "in_process_rust": in_process}
    worker = Worker(binary, fallback)
    clean = False
    try:
        edge_cases = _edge_checks({**controls, "worker": lambda text: worker.batch((text,))[0][0]})
        arms = _measure(selected.cases, worker, controls)
        clean = True
    finally:
        worker.close(clean)
    return {"version": 1, "scope": "development replay, no fresh holdout",
            "host": _host(), "data": _metadata(selected), "extension_version": version("distill-webhook-native"),
            "worker_sha256": sha256(binary.read_bytes()).hexdigest(), "edge_cases": edge_cases,
            "extension_deferrals": sum(extract(case.raw.encode("utf-8")) is None for case in selected.cases),
            "arms": arms}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, compare(args.archive_directory, args.binary))
