"""Benchmark nested extraction on separately sampled GitHub public event archives."""
import argparse
from hashlib import sha256
from math import ceil
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns

from distillanything.codec import digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.unicode_nfc import beacon
from experiments.webhook_baselines import BASELINES, POINTER
from experiments.webhook_cost import price_run
from experiments.webhook_source import sample

DEV_ARCHIVE = "2025-02-03-14.json.gz"
HOLDOUT_ARCHIVE = "2025-04-07-14.json.gz"
DEV_COUNT = 128
HOLDOUT_COUNT = 512
ROUNDS = 9
DEV_SEED = "distill-webhook-public-development-v1"
ROOT = Path(__file__).parent
FROZEN_FILES = ("webhook_benchmark.py", "webhook_baselines.py", "webhook_source.py", "webhook_cost.py")

WORKFLOW = {
    "version": 1, "name": "github_pr_base_branch", "permissions": [], "fallback": "baseline_once",
    "nodes": [
        {"id": "parsed", "op": "json_object", "args": ["input"], "config": [], "observed": False},
        {"id": "target", "op": "json_text_at", "args": ["parsed"], "config": [POINTER], "observed": False},
        {"id": "clean", "op": "string_steps", "args": ["target"], "config": ["strip", "lower"], "observed": False},
    ],
    "output": "clean",
}


def identities():
    return {filename: sha256((ROOT / filename).read_bytes()).hexdigest() for filename in FROZEN_FILES}


def _percentile95(values):
    return sorted(values)[ceil(len(values) * .95) - 1]


def _selection_commitment(cases):
    return digest([[sha256(case.raw.encode("utf-8")).hexdigest(), case.expected] for case in cases])


def _metadata(sampling):
    return {"archive_sha256": sampling.archive_sha256, "selection_sha256": _selection_commitment(sampling.cases),
            "eligible_repos": sampling.eligible_repos, "eligible_events": sampling.eligible_events,
            "selected": len(sampling.cases)}


def _sample_exact(limit, path, seed, *, exclude=frozenset()):
    selected = sample(limit, path, seed, exclude=exclude)
    if len(selected.cases) != limit:
        raise ValueError(f"source did not contain {limit} eligible repository clusters")
    return selected


def _host():
    return {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()}


def _edge_checks(runners):
    prefix = '{"payload":{"pull_request":{"base":{"ref":"  Main  "}}}'
    invalid = Outcome("inconclusive", reason="invalid JSON", fallback=True)
    missing = Outcome("inconclusive", reason="JSON Pointer does not resolve", fallback=True)
    expected = (
        (prefix + "}", Outcome("ok", "main")),
        (prefix + ',"noise":{"x":1,"x":2}}', invalid),
        (prefix + ',"noise":1e9999}', invalid),
        (prefix + ',"noise":' + "[" * 66 + "0" + "]" * 66 + "}", invalid),
        (prefix + ',"noise":"', invalid),
        ('{"payload":{"pull_request":[]}}', missing),
        ('{"payload":{"pull_request":{"base":{}}}}', missing),
        ('{"payload":{"pull_request":{"base":{"ref":3}}}}',
         Outcome("inconclusive", reason="JSON Pointer must resolve to text", fallback=True)),
        (prefix + ',"noise":"' + "x" * 65_536 + '"}',
         Outcome("inconclusive", reason="input must be UTF-8 text within the byte budget", fallback=True)),
    )
    for name, runner in runners.items():
        for index, (raw, outcome) in enumerate(expected, 1):
            if runner(raw) != outcome:
                raise ValueError(f"{name} failed authored contract case {index}")
    return len(expected)


def _measure(cases, runners):
    expected = [Outcome("ok", case.expected) for case in cases]
    names = tuple(runners)
    data = {name: {"wall_ns_by_case": [], "execution_wall_ns": [], "verification_wall_ns": []} for name in names}
    for repeat in range(ROUNDS + 1):
        start_index = repeat % len(names)
        for name in names[start_index:] + names[:start_index]:
            runner = runners[name]
            # Measure individual latency separately from batched execution totals.
            if repeat:
                durations, timed_results = [], []
                for case in cases:
                    start = perf_counter_ns()
                    outcome = runner(case.raw)
                    end = perf_counter_ns()
                    durations.append(end - start)
                    timed_results.append(outcome)
                if timed_results != expected:
                    raise ValueError(f"{name} disagreed with independent labels in latency measurement")
                data[name]["wall_ns_by_case"].append(durations)
            start = perf_counter_ns()
            actual = [runner(case.raw) for case in cases]
            end = perf_counter_ns()
            if actual != expected:
                raise ValueError(f"{name} disagreed with independent labels on round {repeat}")
            checked = perf_counter_ns()
            if repeat:
                data[name]["execution_wall_ns"].append(end - start)
                data[name]["verification_wall_ns"].append(checked - end)
    return {name: {
        **values,
        "p95_per_case_median_ns": _percentile95([median(case) for case in zip(*values["wall_ns_by_case"], strict=True)]),
        "p95_pooled_ns": _percentile95([duration for row in values["wall_ns_by_case"] for duration in row]),
        "exact_cases": len(cases),
    } for name, values in data.items()}


def development(directory):
    dev = _sample_exact(DEV_COUNT, directory / DEV_ARCHIVE, DEV_SEED)
    artifact = compile_workflow(parse(WORKFLOW))
    checks = _edge_checks({"candidate": prepare_artifact(artifact), **BASELINES})
    metrics = _measure(dev.cases, BASELINES)
    primary = min(metrics, key=lambda name: (metrics[name]["p95_per_case_median_ns"], name))
    return {"data": _metadata(dev), "controls": metrics, "selected": primary,
            "authored_contract_cases": checks, "artifact_sha256": artifact["sha256"],
            "source_sha256": identities(), "host": _host()}


def holdout(directory, freeze, dev_report, approved_costs=None):
    if dev_report["source_sha256"] != identities() or freeze["source_sha256"] != identities():
        raise ValueError("comparison source differs from the frozen source")
    if freeze["dev_report_sha256"] != digest(dev_report) or freeze["baseline"] != dev_report["selected"]:
        raise ValueError("development baseline commitment mismatch")
    if _host() != dev_report["host"]:
        raise ValueError("holdout must run on the frozen development runtime class")
    pulse = beacon(freeze["round"])
    dev = _sample_exact(DEV_COUNT, directory / DEV_ARCHIVE, DEV_SEED)
    if _metadata(dev) != dev_report["data"]:
        raise ValueError("development sample commitment mismatch")
    evaluation = _sample_exact(HOLDOUT_COUNT, directory / HOLDOUT_ARCHIVE, pulse["randomness"],
                               exclude={case.repo for case in dev.cases})
    if {case.repo for case in dev.cases} & {case.repo for case in evaluation.cases}:
        raise ValueError("development and holdout repository clusters overlap")
    setup = {}
    start = perf_counter_ns()
    baseline = BASELINES[freeze["baseline"]]
    setup["direct"] = perf_counter_ns() - start
    start = perf_counter_ns()
    artifact = compile_workflow(parse(WORKFLOW))
    candidate = prepare_artifact(artifact, expected_sha256=freeze["artifact_sha256"])
    setup["compiled"] = perf_counter_ns() - start
    metrics = _measure(evaluation.cases, {"direct": baseline, "compiled": candidate})
    for arm, values in metrics.items():
        values["cost"] = price_run(
            attempt_count=len(evaluation.cases) * ROUNDS, supported_accepted=values["exact_cases"] * ROUNDS,
            setup_wall_ns=setup[arm], execution_wall_ns=sum(values["execution_wall_ns"]),
            verification_wall_ns=sum(values["verification_wall_ns"]),
            reference_sku=freeze["reference_sku"], approved_costs=approved_costs[arm] if approved_costs else None,
        )
    return {"version": 1, "scope": "public GitHub events, one authentic event per repository cluster",
            "freeze_sha256": digest(freeze), "source_sha256": identities(), "baseline": freeze["baseline"],
            "artifact_sha256": freeze["artifact_sha256"], "beacon": pulse, "host": _host(), "rounds": ROUNDS,
            "development": _metadata(dev), "holdout": _metadata(evaluation), "arms": metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("development", "holdout"))
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--development-report", type=Path)
    parser.add_argument("--approved-costs", type=Path)
    args = parser.parse_args()
    if args.mode == "development":
        report = development(args.archive_directory)
    else:
        if not args.freeze or not args.development_report:
            parser.error("holdout requires --freeze and --development-report")
        report = holdout(args.archive_directory, load(args.freeze), load(args.development_report),
                         load(args.approved_costs) if args.approved_costs else None)
    write_new(args.output, report)


if __name__ == "__main__":
    main()
