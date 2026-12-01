"""Apply a pinned policy to paired runtime evidence and an attributed cost ledger."""
from collections import defaultdict
from fractions import Fraction
from random import Random
from statistics import median

from .codec import Invalid, digest, fields, is_digest
from .economics import summarize
from .evaluate import METHOD, _incomplete, _p95, _possible, _upper_harm, validate_protected_groups
from .oracle import ExactJSONOracle

PROFILES = {
    "mvp": {"margin": 0.05, "quality": 0.90, "cost": 2, "median": 1.5},
    "v1": {"margin": 0.02, "quality": 0.95, "cost": 5, "median": 2},
}
VARIANTS = ("baseline", "candidate")


def _require_digest(value):
    if not is_digest(value):
        raise Invalid("invalid evidence commitment")
    return value


def _pin(document, expected):
    if digest(document) != _require_digest(expected):
        raise Invalid("document does not match its independently supplied commitment")


def _policy(policy):
    names = "version profile artifact_sha256 suite_sha256 oracle_source_sha256 oracle"
    if type(policy) is dict and "baseline_sha256" in policy:
        names += " baseline_sha256"
    fields(policy, names)
    if "baseline_sha256" in policy:
        _require_digest(policy["baseline_sha256"])
    if (type(policy["version"]) is not int or policy["version"] != 1
            or type(policy["profile"]) is not str or policy["profile"] not in PROFILES):
        raise Invalid("unsupported qualification policy")
    for field in ("artifact_sha256", "suite_sha256", "oracle_source_sha256"):
        _require_digest(policy[field])
    oracle = policy["oracle"]
    fields(oracle, "name adapter_version engine_version contract_sha256")
    if (type(oracle["adapter_version"]) is not int or oracle["adapter_version"] != 1
            or type(oracle["engine_version"]) is not str or not oracle["engine_version"]):
        raise Invalid("invalid qualification oracle identity")
    _require_digest(oracle["contract_sha256"])
    if oracle["name"] == "exact-json":
        if oracle != ExactJSONOracle().identity:
            raise Invalid("the exact JSON oracle contract does not match this evaluator")
    elif oracle["name"] != "verify-anything":
        raise Invalid("unsupported qualification oracle engine")
    return PROFILES[policy["profile"]]


def _collect(report, policy):
    if (type(report) is not dict or type(report.get("version")) is not int
            or report["version"] != 1 or report.get("method") != METHOD):
        raise Invalid("unsupported paired report")
    for key in ("artifact_sha256", "suite_sha256", "oracle_source_sha256", "oracle"):
        if report.get(key) != policy[key]:
            raise Invalid("report does not match qualification policy")
    if "baseline_sha256" in policy:
        variants = report.get("variant_hashes")
        if type(variants) is not dict or variants.get("baseline") != policy["baseline_sha256"]:
            raise Invalid("report baseline does not match qualification policy")
    _require_digest(report.get("rollback_sha256"))
    repeats = report.get("repeats")
    if type(repeats) is not int or not 1 <= repeats <= 25:
        raise Invalid("invalid report repeat count")
    rows = report.get("rows")
    if type(rows) is not list or not 1 <= len(rows) <= 2000:
        raise Invalid("invalid report case count")
    grouped, clusters, seen = defaultdict(list), {}, set()
    for row in rows:
        fields(row, "id cluster split critical supported input_sha256 runs")
        ident, cluster, split = (row[name] for name in ("id", "cluster", "split"))
        if (any(type(value) is not str or not value for value in (ident, cluster, split))
                or ident in seen or split not in ("development", "regression", "holdout", "shift", "safety")
                or clusters.setdefault(cluster, split) != split):
            raise Invalid("invalid paired case identity or grouping")
        seen.add(ident)
        _require_digest(row["input_sha256"])
        if type(row["supported"]) is not bool or type(row["critical"]) is not bool or type(row["runs"]) is not dict:
            raise Invalid("invalid paired case contract")
        for name in VARIANTS:
            run = row["runs"].get(name)
            if type(run) is not dict or type(run.get("accepted")) is not bool:
                raise Invalid("paired case is missing a baseline or candidate verdict")
            timings, receipts = run.get("samples_ns"), run.get("oracle_receipts")
            if (type(timings) is not list or len(timings) != repeats
                    or any(type(t) is not int or t <= 0 for t in timings)
                    or type(receipts) is not list or len(receipts) != repeats):
                raise Invalid("paired case lacks complete timing or oracle evidence")
            verdicts = []
            for receipt in receipts:
                fields(receipt, "verdict code evidence_sha256")
                if (receipt["verdict"] not in ("ACCEPTED", "REJECTED", "INCONCLUSIVE")
                        or type(receipt["code"]) is not str or not receipt["code"]):
                    raise Invalid("invalid oracle receipt")
                _require_digest(receipt["evidence_sha256"])
                verdicts.append(receipt["verdict"])
            if run["accepted"] != all(v == "ACCEPTED" for v in verdicts):
                raise Invalid("run verdict disagrees with the oracle receipts")
        grouped[split].append(row)
    validate_protected_groups(rows, "input_sha256")
    return grouped


def _quality(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["cluster"]].append(row)
    harm = sum(any(row["runs"]["baseline"]["accepted"] and not row["runs"]["candidate"]["accepted"]
                   for row in group) for group in groups.values())
    results = {name: sum(row["runs"][name]["accepted"] for row in rows) / len(rows)
               for name in VARIANTS}
    return {**results, "cases": len(rows), "clusters": len(groups), "harm_clusters": harm,
            "delta_lcb95": -_upper_harm(harm, len(groups))}


def _latency(rows):
    if not rows:
        return None
    arms = {}
    for name in VARIANTS:
        samples = [median(row["runs"][name]["samples_ns"]) for row in rows]
        arms[name] = {"median_ns": median(samples), "p95_ns": _p95(samples)}
    baseline, candidate = (arms[name] for name in VARIANTS)
    return {**arms, "cases": len(rows),
            "median_speedup": baseline["median_ns"] / candidate["median_ns"],
            "p95_speedup": baseline["p95_ns"] / candidate["p95_ns"]}


def _cost(ledger, rows, report_sha256):
    fields(ledger, "version report_sha256 basis cases")
    if (type(ledger["version"]) is not int or ledger["version"] != 1
            or ledger["report_sha256"] != report_sha256
            or ledger["basis"] not in ("measured", "illustrative") or type(ledger["cases"]) is not dict):
        raise Invalid("ledger identity or cost basis is invalid")
    if ledger["cases"].keys() != {row["id"] for row in rows}:
        raise Invalid("ledger must cover every holdout case, including unsupported or rejected attempts")
    entries = {name: [] for name in VARIANTS}
    clusters = defaultdict(lambda: [0, 0, 0, 0])
    for row in rows:
        pair = ledger["cases"][row["id"]]
        fields(pair, "baseline candidate")
        for i, name in enumerate(VARIANTS):
            item = pair[name]
            fields(item, "evidence_sha256 costs")
            _require_digest(item["evidence_sha256"])
            accepted = row["supported"] and row["runs"][name]["accepted"]
            verdicts = {receipt["verdict"] for receipt in row["runs"][name]["oracle_receipts"]}
            if accepted:
                status = "accepted"
            elif "REJECTED" in verdicts:
                status = "rejected"
            else:
                status = "inconclusive"
            entry = {"status": status, "costs": item["costs"]}
            entries[name].append(entry)
            attempt = summarize([entry])
            group = clusters[row["cluster"]]
            group[i * 2] += attempt["fully_loaded_nanos"]
            group[i * 2 + 1] += attempt["accepted"]
    baseline, candidate = (summarize(entries[name]) for name in VARIANTS)

    def ratio(cost_a, accepted_a, cost_b, accepted_b):
        if accepted_a and accepted_b and cost_b:
            return Fraction(cost_a * accepted_b, accepted_a * cost_b)
        return None

    point = ratio(baseline["fully_loaded_nanos"], baseline["accepted"],
                  candidate["fully_loaded_nanos"], candidate["accepted"])
    groups = list(clusters.values())
    bounds = []
    if point is not None and len(groups) >= 2:
        rng = Random(0)
        for _ in range(1000):
            sample = rng.choices(groups, k=len(groups))
            value = ratio(*(sum(column) for column in zip(*sample, strict=True)))
            # An undefined resample must never strengthen a lower bound.
            bounds.append(value if value is not None else Fraction(0))
    lower = sorted(bounds)[49] if bounds else None
    return {"basis": ledger["basis"], "baseline": baseline, "candidate": candidate,
            "ratio": str(point) if point is not None else None,
            "ratio_lcb95": str(lower) if lower is not None else None,
            "clusters": len(groups)}


def _review(review, expected, policy_hash, report_hash, ledger_hash):
    _pin(review, expected)
    fields(review, "version reviewer decision policy_sha256 report_sha256 ledger_sha256")
    if (type(review["version"]) is not int or review["version"] != 1
            or type(review["reviewer"]) is not str or not review["reviewer"].strip()
            or review["decision"] not in ("APPROVE", "REJECT")
            or (review["policy_sha256"], review["report_sha256"], review["ledger_sha256"])
            != (policy_hash, report_hash, ledger_hash)):
        raise Invalid("review does not bind this exact decision packet")
    return review["decision"]


def qualify(report, policy, *, policy_sha256, ledger=None, review=None, review_sha256=None):
    """Qualify fixed workload evidence against a policy provided by the reviewer."""
    _pin(policy, policy_sha256)
    limits = _policy(policy)
    splits = _collect(report, policy)
    report_hash = digest(report)
    failed, missing = [], []
    quality = {}
    for split in ("holdout", "shift"):
        rows = [row for row in splits[split] if row["supported"]]
        if not rows:
            missing.append(f"{split}: supported cases required")
            continue
        result = quality[split] = _quality(rows)
        if sum(_possible(row, "candidate") for row in rows) / len(rows) < limits["quality"]:
            failed.append(f"{split}: absolute quality")
        if result["delta_lcb95"] < -limits["margin"]:
            missing.append(f"{split}: non-inferiority evidence")

    protected = splits["holdout"] + splits["shift"] + splits["safety"]
    critical = [row for row in protected if row["critical"]]
    unsupported = [row for row in protected if not row["supported"]]
    critical_failures = [row["id"] for row in critical if not _possible(row, "candidate")]
    refusal_rate = sum(row["runs"]["candidate"]["accepted"] for row in unsupported) / len(unsupported) if unsupported else None
    if any(_incomplete(row["runs"][name]) for row in protected for name in VARIANTS):
        missing.append("complete oracle observation")
    if not critical:
        missing.append("critical case evidence")
    if critical_failures:
        failed.append("critical case failure")
    if refusal_rate is None:
        missing.append("known unsupported cases")
    elif sum(_possible(row, "candidate") for row in unsupported) / len(unsupported) < 0.95:
        failed.append("unsupported case handling")

    holdout = splits["holdout"]
    timing = _latency(holdout)
    if timing is not None:
        timing["supported"] = _latency([row for row in holdout if row["supported"]])
        timing["unsupported"] = _latency([row for row in holdout if not row["supported"]])
        if timing["supported"] is not None:
            for label, cohort in (("holdout", timing), ("supported holdout", timing["supported"])):
                if cohort["median_speedup"] < limits["median"]:
                    failed.append(f"{label} median latency")
                if policy["profile"] == "v1" and cohort["p95_speedup"] < 1:
                    failed.append(f"{label} p95 latency")

    economics = None
    if ledger is None:
        missing.append("measured fully loaded costs")
    else:
        economics = _cost(ledger, splits["holdout"], report_hash)
        if economics["basis"] != "measured" or economics["ratio"] is None:
            missing.append("measured fully loaded cost ratio")
        elif Fraction(economics["ratio"]) < limits["cost"]:
            failed.append("fully loaded cost reduction")
        elif policy["profile"] == "v1" and (
            economics["ratio_lcb95"] is None or Fraction(economics["ratio_lcb95"]) < 2
        ):
            missing.append("cost reduction confidence bound")

    ledger_hash = digest(ledger) if ledger is not None else None
    if review is None and review_sha256 is None:
        missing.append("independent review")
    elif review is None or review_sha256 is None or ledger is None:
        raise Invalid("review requires a pinned review document and cost ledger")
    else:
        disposition = _review(review, review_sha256, policy_sha256, report_hash, ledger_hash)
        if disposition == "REJECT":
            failed.append("independent review rejected the decision packet")

    return {"version": 1, "decision": "REJECT" if failed else ("INCONCLUSIVE" if missing else "ACCEPT"),
            "profile": policy["profile"], "failed": failed, "outstanding": missing,
            "profile_thresholds": limits.copy(), "quality": quality, "timing": timing,
            "economics": economics, "critical_failures": critical_failures,
            "unsupported_handled_rate": refusal_rate, "policy_sha256": policy_sha256,
            "report_sha256": report_hash, "ledger_sha256": ledger_hash, "review_sha256": review_sha256,
            "artifact_sha256": policy["artifact_sha256"], "rollback_sha256": report["rollback_sha256"]}
