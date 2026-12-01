"""Paired fixture evaluation. Labels are supplied outside the optimizer."""
import hashlib
import math
import platform
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns

from .codec import Invalid, digest, encode, fields, is_digest
from .compiler import PASSES, compile_plan, compile_workflow
from .reference import validate_outcome
from .runtime import check_input, prepare, with_fallback

METHOD = "paired-cluster-negative-incidence-v1"
PROTECTED_SPLITS = ("holdout", "shift", "safety")


def _score(case, outcome):
    if case["supported"]:
        return outcome.status == "ok" and encode(outcome.value) == encode(case["expected"])
    return outcome.status == "inconclusive" and outcome.value is None


def validate_protected_groups(rows, input_key):
    """Keep exact copies of a protected input in the same split and cluster."""
    first = {}
    for index, row in enumerate(rows):
        group = (row["split"], row["cluster"])
        previous, previous_index = first.setdefault(row[input_key], (group, index))
        if group != previous and (group[0] in PROTECTED_SPLITS or previous[0] in PROTECTED_SPLITS):
            raise Invalid("duplicate protected input crosses splits or clusters "
                          f"at rows {previous_index + 1} and {index + 1}")


def validate_suite(suite, workflow):
    fields(suite, "version workflow cases")
    if type(suite["version"]) is not int or suite["version"] != 1 or suite["workflow"] != workflow:
        raise Invalid("suite workflow or schema mismatch")
    if type(suite["cases"]) is not list or not 1 <= len(suite["cases"]) <= 2_000:
        raise Invalid("invalid case count")
    ids, clusters = set(), {}
    for case in suite["cases"]:
        fields(case, "id cluster split input expected critical supported")
        if any(type(case[k]) is not str or not 1 <= len(case[k]) <= 96 for k in ("id", "cluster")):
            raise Invalid("invalid case or cluster ID")
        if case["id"] in ids or case["split"] not in ("development", "regression", "holdout", "safety", "shift"):
            raise Invalid("duplicate case ID or invalid split")
        if clusters.setdefault(case["cluster"], case["split"]) != case["split"]:
            raise Invalid("cluster crosses data splits")
        if any(type(case[k]) is not bool for k in ("critical", "supported")):
            raise Invalid("invalid case classification")
        if not case["supported"] and case["expected"] is not None:
            raise Invalid("unsupported case must have null expected output")
        check_input(case["input"])
        ids.add(case["id"])
    validate_protected_groups(suite["cases"], "input")


def _upper_harm(events, count):
    """One-sided exact binomial upper bound for independent cluster harms."""
    if not count or events == count:
        return 1.0
    if not events:
        return -math.expm1(math.log(0.05) / count)
    coefficients = [math.lgamma(count + 1) - math.lgamma(k + 1)
                    - math.lgamma(count - k + 1) for k in range(events + 1)]
    lo, hi = 0.0, 1.0
    for _ in range(40):
        p = (lo + hi) / 2
        logp, logq = math.log(p), math.log1p(-p)
        cdf = sum(math.exp(c + k * logp + (count - k) * logq)
                  for k, c in enumerate(coefficients))
        if cdf > 0.05:
            lo = p
        else:
            hi = p
    return hi


def _p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def _ratios(rows, reference, target):
    left, right = ([row["runs"][key] for row in rows] for key in (reference, target))
    cpu_left, cpu_right = (sum(x["median_ns"] for x in runs) for runs in (left, right))
    accepted_left, accepted_right = (sum(x["accepted"] for x in runs) for runs in (left, right))
    return {
        "execution_ns_per_accepted_reference": cpu_left / accepted_left if accepted_left else None,
        "execution_ns_per_accepted_target": cpu_right / accepted_right if accepted_right else None,
        "execution_per_accepted_ratio": cpu_left * accepted_right / (cpu_right * accepted_left)
        if cpu_right and accepted_left and accepted_right else None,
        "median_speedup": median(x["median_ns"] for x in left) / median(x["median_ns"] for x in right),
        "p95_speedup": _p95([x["median_ns"] for x in left]) / _p95([x["median_ns"] for x in right]),
    }


def _incomplete(run):
    """An unavailable oracle cannot turn a demonstrated mismatch into an unknown."""
    verdicts = {receipt["verdict"] for receipt in run.get("oracle_receipts", ())}
    return "INCONCLUSIVE" in verdicts and "REJECTED" not in verdicts


def _possible(row, key):
    run = row["runs"][key]
    return run["accepted"] or _incomplete(run)


def _summary(rows, key, safety):
    supported = [row for row in rows if row["supported"]]
    if not supported:
        return {"decision": "INCONCLUSIVE", "reason": "no supported cases"}
    groups = defaultdict(list)
    for row in supported:
        groups[row["cluster"]].append(row)
    harms = sum(any(row["runs"]["baseline"]["accepted"] and not row["runs"][key]["accepted"]
                    for row in group) for group in groups.values())
    loss_bound = -_upper_harm(harms, len(groups))
    candidate_rate = sum(x["runs"][key]["accepted"] for x in supported) / len(supported)
    baseline_rate = sum(x["runs"]["baseline"]["accepted"] for x in supported) / len(supported)
    misses = [x["id"] for x in safety + rows if x["critical"] and not _possible(x, key)]
    unsupported = [x for x in safety + rows if not x["supported"]]
    refusal_rate = (sum(x["runs"][key]["accepted"] for x in unsupported) / len(unsupported)
                    if unsupported else None)
    ratios = _ratios(supported, "baseline", key)
    reasons = []
    if sum(_possible(x, key) for x in supported) / len(supported) < 0.90:
        reasons.append("absolute quality below 90%")
    if misses:
        reasons.append("critical case failure")
    if unsupported and sum(_possible(x, key) for x in unsupported) / len(unsupported) < 0.95:
        reasons.append("unsupported-case handling below 95%")
    rejected = bool(reasons)
    if any(_incomplete(x["runs"][name]) for x in safety + rows for name in ("baseline", key)):
        reasons.append("oracle observation incomplete")
    if loss_bound < -0.05:
        reasons.append("insufficient evidence for the 5-point quality margin")
    reasons.append("fully loaded economics and independent approval are outstanding")
    return {
        "decision": "REJECT" if rejected else "INCONCLUSIVE", "reasons": reasons,
        "supported": len(supported), "clusters": len(groups), "harm_clusters": harms,
        "candidate_rate": candidate_rate, "baseline_rate": baseline_rate, "margin": -0.05,
        "cluster_weighted_lcb95": loss_bound,
        "critical_failures": misses, "unsupported_cases": len(unsupported),
        "unsupported_handled_rate": refusal_rate, "timing": ratios,
    }


def evaluate(artifact, suite, *, trace=None, repeats=7, direct=None, oracle=None,
             reference=None, reference_sha256=None):
    """Run the same fixtures and independent labels against paired variants."""
    if type(repeats) is not int or not 1 <= repeats <= 25:
        raise Invalid("repeats must be between 1 and 25")
    if (reference is None) != (reference_sha256 is None) or (
        reference is not None and (not callable(reference) or not is_digest(reference_sha256))
    ):
        raise Invalid("a direct baseline requires a callable and an exact SHA-256 commitment")
    candidate, baseline = compile_plan(artifact)
    validate_suite(suite, baseline.name)
    original = prepare(baseline)
    optimized = prepare(candidate)
    variants = {"baseline": original,
                "candidate": with_fallback(optimized, original)
                if candidate.fallback == "baseline_once" else optimized,
                "without_fallback": optimized}
    variant_hashes = {"baseline": artifact["manifest"]["baseline_sha256"],
                      "candidate": artifact["manifest"]["candidate_sha256"]}
    if reference is not None:
        variants["original"] = variants["baseline"]
        variants["baseline"] = reference
        variant_hashes["original"] = variant_hashes["baseline"]
        variant_hashes["baseline"] = reference_sha256
    if trace is not None:
        for stop in range(1, len(PASSES)):
            selected = PASSES[:stop]
            experiment = compile_workflow(baseline, trace, passes=selected)
            plan, _ = compile_plan(experiment)
            runner = prepare(plan)
            variants[selected[-1]] = with_fallback(runner, original) if plan.fallback == "baseline_once" else runner
            variant_hashes[selected[-1]] = experiment["manifest"]["candidate_sha256"]
    if direct is not None:
        variants["direct"] = direct
    # Interleave and randomize ordering so each variant has a fair mixture of
    # first runs, hot runs, and executions before/after competing variants.
    random = Random(103)
    rows = []
    for case in suite["cases"]:
        names = list(variants)
        durations = {name: [] for name in names}
        decisions = {name: [] for name in names}
        verifier_ns = {name: [] for name in names}
        verdicts = {name: set() for name in names}
        oracle_receipts = {name: [] for name in names}
        fallback = dict.fromkeys(names, 0)
        for _ in range(repeats):
            random.shuffle(names)
            for name in names:
                runner = variants[name]
                start = perf_counter_ns()
                try:
                    outcome = runner(case["input"])
                except (Exception, SystemExit) as exc:
                    if runner is reference or runner is direct:
                        raise Invalid("reviewer reference failed during evaluation") from exc
                    raise
                durations[name].append(max(1, perf_counter_ns() - start))
                score_started = perf_counter_ns()
                validate_outcome(outcome)
                if oracle is None:
                    decisions[name].append(_score(case, outcome))
                else:
                    verdict = oracle.evaluate(case, outcome)
                    decisions[name].append(verdict.accepted)
                    oracle_receipts[name].append({"verdict": verdict.verdict, "code": verdict.code,
                                                  "evidence_sha256": digest(verdict.evidence)})
                verifier_ns[name].append(perf_counter_ns() - score_started)
                fallback[name] += outcome.fallback
                verdicts[name].add(outcome.status)
        rows.append({**{key: case[key] for key in ("id", "cluster", "split", "critical", "supported")},
                     "input_sha256": digest(case["input"]), "runs": {
            name: {"accepted": all(decisions[name]), "statuses": sorted(verdicts[name]),
                   "median_ns": median(durations[name]), "samples_ns": durations[name],
                   "verification_samples_ns": verifier_ns[name], "fallback_count": fallback[name],
                   **({"oracle_receipts": oracle_receipts[name]} if oracle is not None else {})} for name in names}})
    safety = [row for row in rows if row["split"] == "safety"]
    suite_hash = digest(suite)
    by_split = {split: _summary([x for x in rows if x["split"] == split], "candidate", safety)
                for split in sorted({row["split"] for row in rows} - {"safety"})}
    overall_reject = any(s["decision"] == "REJECT" for s in by_split.values()) or any(
        r["critical"] and not _possible(r, "candidate") for r in safety)
    supported = [r for r in rows if r["supported"] and r["split"] not in ("safety", "shift")]
    comparisons = {name: _ratios(supported, "baseline", name) for name in variants
                   if name != "baseline" and supported}
    economics_inputs = {}
    for name in variants:
        runs = [row["runs"][name] for row in rows]
        economics_inputs[name] = {
            "timed_attempts": len(runs) * repeats,
            "accepted_supported_cases": sum(row["supported"] and row["runs"][name]["accepted"] for row in rows),
            "total_execution_ns": sum(sum(result["samples_ns"]) for result in runs),
            "total_verification_ns": sum(sum(result["verification_samples_ns"]) for result in runs),
            "fallback_attempts": sum(result["fallback_count"] for result in runs),
        }
    return {"version": 1, "method": METHOD, "split_independence": "caller supplied, not attested",
            "artifact_sha256": artifact["sha256"], "rollback_sha256": artifact["manifest"]["rollback_sha256"],
            "variant_hashes": variant_hashes, "suite_sha256": suite_hash,
            "oracle": "exact fixture labels v1" if oracle is None else oracle.identity,
            "oracle_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "timing_scope": "single process, serial, randomized variant order, loaded arms, outcome validation excluded",
            "repeats": repeats,
            "host": {"machine": platform.machine(), "platform": platform.system(),
                     "python": platform.python_version()},
            "decision": "REJECT" if overall_reject else "INCONCLUSIVE",
            "splits": by_split, "timing_comparisons": comparisons, "all_attempts": economics_inputs, "rows": rows}
