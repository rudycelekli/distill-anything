"""Run a dependency-free holdout review rehearsal with synthetic cases."""
import argparse
import hashlib
from pathlib import Path

from distillanything.codec import digest, write_new
from distillanything.compiler import compile_workflow
from distillanything.custody import evaluate_protected, export_receipt, freeze
from distillanything.measurement import build_ledger, cost_template
from distillanything.qualification import qualify
from distillanything.runtime import capture
from examples.benchmark import direct_json, make_suite, workflow

NAME = "ticket_extraction"
KEYS = ("priority", "summary")


def direct(text):
    return direct_json(text, KEYS)


def _observations(report, report_hash):
    assumptions = digest("synthetic reviewer rehearsal, no monetary evidence")
    observations = cost_template(report, report_sha256=report_hash)
    for row in report["rows"]:
        attempts = observations["attempts"].get(row["id"])
        if attempts is None:
            continue
        for name, rows in attempts.items():
            arm = row["runs"][name]
            usages = zip(arm["samples_ns"], arm["verification_samples_ns"], strict=True)
            for index, (attempt, (execution, verification)) in enumerate(zip(rows, usages, strict=True)):
                usage = execution + verification
                attempt["costs"]["compute"] = {
                    "kind": "rate", "unit": "nanosecond", "quantity": usage,
                    "nanodollars_per_unit": {"numerator": 1, "denominator": 10_000},
                    "rate_basis": "reference",
                    "usage_sha256": digest([report_hash, row["id"], name, index, usage]),
                    "rate_sha256": assumptions,
                }
    return observations


def rehearse(directory):
    directory.mkdir(mode=0o700, parents=True)
    suite = make_suite(NAME)
    graph = workflow(NAME, KEYS)
    trace_input = next(case["input"] for case in suite["cases"] if case["split"] == "development")
    artifact = compile_workflow(graph, capture(graph, trace_input))
    suite["cases"] = [case for case in suite["cases"] if case["split"] in ("holdout", "shift", "safety")]
    # Include both the wrapper and its direct Python implementation in the pin.
    reference_hash = digest({path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in (Path(__file__), Path(__file__).with_name("benchmark.py"))})
    lock = freeze(artifact, suite, artifact_sha256=artifact["sha256"], profile="mvp",
                  repeats=1, reference_sha256=reference_hash)
    lock_hash = digest(lock)
    report = evaluate_protected(artifact, suite, lock, lock_sha256=lock_hash,
                                reference=direct, reference_sha256=reference_hash)
    report_hash = digest(report)
    observations = _observations(report, report_hash)
    costs = build_ledger(report, observations, report_sha256=report_hash,
                         observations_sha256=digest(observations))
    decision = qualify(report, lock["policy"], policy_sha256=digest(lock["policy"]))
    receipt = export_receipt(lock, report, lock_sha256=lock_hash, report_sha256=report_hash)
    receipt["study"] = "synthetic-rehearsal"
    for name, value in (("lock", lock), ("report", report), ("cost-diagnostics", costs),
                        ("decision", decision), ("aggregate", receipt)):
        write_new(directory / f"{name}.json", value)
    if decision["decision"] == "ACCEPT" or costs["status"] != "incomplete":
        raise RuntimeError("the rehearsal unexpectedly produced promotable evidence")
    holdout = [row for row in report["rows"] if row["split"] == "holdout" and row["supported"]]
    if len(holdout) != 30 or not all(
        row["runs"][name]["accepted"] for row in holdout for name in ("baseline", "candidate")
    ):
        raise RuntimeError("the rehearsal detected a correctness regression")
    if receipt["cohorts"]["holdout"]["supported"] != {"suppressed": True}:
        raise RuntimeError("the rehearsal exposed a cohort with too few independent clusters")
    return decision, costs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="a new directory for rehearsal evidence")
    args = parser.parse_args()
    try:
        decision, costs = rehearse(args.directory)
    except FileExistsError:
        parser.error("the rehearsal output directory already exists")
    print(f"{args.directory / 'aggregate.json'}")
    print(f"Qualification {decision['decision']} | Cost evidence {costs['status']}")


if __name__ == "__main__":
    main()
