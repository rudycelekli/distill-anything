"""Compare independently scoped evaluation windows without mutating deployments."""
from collections import Counter
from fractions import Fraction
from statistics import median

from .codec import Invalid, digest
from .evaluate import _incomplete, _p95
from .qualification import _collect, _pin, _policy


def _window(report, policy):
    grouped = _collect(report, policy)
    rows = grouped["holdout"] + grouped["shift"]
    supported = [row for row in rows if row["supported"]]
    protected = rows + grouped["safety"]
    pending = any(_incomplete(row["runs"]["candidate"]) for row in protected)
    failures = [row["id"] for row in protected if row["critical"]
                and not row["runs"]["candidate"]["accepted"] and not _incomplete(row["runs"]["candidate"])]
    if any(type(row["runs"]["candidate"].get("fallback_count")) is not int
           or not 0 <= row["runs"]["candidate"]["fallback_count"] <= report["repeats"] for row in rows):
        raise Invalid("drift windows require complete fallback counts")
    return {"supported": len(supported),
            "accepted": sum(row["runs"]["candidate"]["accepted"] for row in supported),
            "critical_failures": failures, "incomplete_observations": pending,
            "median_ns": median([median(row["runs"]["candidate"]["samples_ns"]) for row in rows]) if rows else None,
            "p95_ns": _p95([median(row["runs"]["candidate"]["samples_ns"]) for row in rows]) if rows else None,
            "fallback_rate": sum(row["runs"]["candidate"]["fallback_count"] for row in rows)
            / (len(rows) * report["repeats"]) if rows else None,
            "clusters": dict(Counter(row["cluster"] for row in rows))}


def _measured_cost(cost, report):
    if type(cost) is not dict or cost.get("report_sha256") != digest(report):
        raise Invalid("cost receipt belongs to another report")
    economics = cost.get("economics")
    if type(economics) is not dict or economics.get("basis") != "measured":
        return None
    unit = economics.get("candidate", {})
    if type(unit) is not dict:
        raise Invalid("invalid cost receipt")
    total, accepted = unit.get("fully_loaded_nanos"), unit.get("accepted")
    if type(total) is not int or total < 0 or type(accepted) is not int or accepted < 0:
        raise Invalid("invalid cost receipt")
    return Fraction(total, accepted) if accepted else None


def _mix_distance(left, right):
    left_total, right_total = sum(left.values()), sum(right.values())
    if not left_total or not right_total:
        return None
    return sum(abs(Fraction(left.get(cluster, 0), left_total) - Fraction(right.get(cluster, 0), right_total))
               for cluster in left.keys() | right.keys()) / 2


def compare_windows(previous, current, previous_policy, current_policy, *, previous_sha256,
                    current_sha256, previous_cost=None, current_cost=None):
    """Determine when new evidence warrants freezing promotion for investigation."""
    _pin(previous_policy, previous_sha256)
    _pin(current_policy, current_sha256)
    _policy(previous_policy)
    _policy(current_policy)
    for key in ("profile", "oracle", "oracle_source_sha256"):
        if previous_policy[key] != current_policy[key]:
            raise Invalid("drift windows must use the same profile and verifier")
    if (type(previous) is not dict or type(current) is not dict
            or previous.get("timing_scope") != current.get("timing_scope")
            or not previous.get("timing_scope") or previous.get("host") != current.get("host")):
        raise Invalid("drift windows must have matching measurement environments")
    left, right = _window(previous, previous_policy), _window(current, current_policy)
    triggers, outstanding = [], []
    if right["critical_failures"]:
        triggers.append("current critical failure")
    if not left["supported"] or not right["supported"] or left["incomplete_observations"] or right["incomplete_observations"]:
        outstanding.append("complete independently verified supported samples in both windows")
        quality_change = None
    else:
        quality_change = Fraction(right["accepted"], right["supported"]) - Fraction(left["accepted"], left["supported"])
        if quality_change < -Fraction(2, 100):
            triggers.append("accepted outcome rate dropped by more than two percentage points")
    if (previous_cost is None) != (current_cost is None):
        raise Invalid("supply both measured cost receipts or omit both")
    cost_change = None
    if previous_cost is not None:
        old_cost, new_cost = _measured_cost(previous_cost, previous), _measured_cost(current_cost, current)
        if old_cost is not None and old_cost > 0 and new_cost is not None:
            cost_change = (new_cost - old_cost) / old_cost
            if cost_change > Fraction(20, 100):
                triggers.append("fully loaded cost per accepted outcome rose by more than 20 percent")
    if cost_change is None:
        outstanding.append("comparable measured cost per accepted outcome")
    mix_distance = _mix_distance(left["clusters"], right["clusters"])
    return {"version": 1, "decision": "FREEZE" if triggers else ("INCONCLUSIVE" if outstanding else "CLEAR"),
            "triggers": triggers, "outstanding": outstanding,
            "previous_report_sha256": digest(previous), "current_report_sha256": digest(current),
            "previous_artifact_sha256": previous_policy["artifact_sha256"],
            "current_artifact_sha256": current_policy["artifact_sha256"],
            "current_baseline_rollback_sha256": current["rollback_sha256"],
            "quality_change": float(quality_change) if quality_change is not None else None,
            "cost_change": str(cost_change) if cost_change is not None else None,
            "cluster_mix_distance": float(mix_distance) if mix_distance is not None else None,
            "previous": left, "current": right}
