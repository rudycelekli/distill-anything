"""Exact money accounting for externally collected run ledgers."""
from fractions import Fraction
from math import ceil

from .codec import Invalid, fields

CATEGORIES = ("inference", "tools", "compute", "retries", "fallback", "verification",
              "human_oversight", "allocated_development", "allocated_training", "allocated_maintenance")


def _number(value):
    if type(value) is not int or value < 0:
        raise Invalid("money and counts must be nonnegative integers")
    return value


def summarize(entries):
    """All costs are USD nanodollars. Categories must be mutually exclusive."""
    if type(entries) is not list or not entries:
        raise Invalid("a nonempty attempt ledger is required")
    total = dict.fromkeys(CATEGORIES, 0)
    accepted = 0
    for entry in entries:
        fields(entry, "status costs")
        if entry["status"] not in ("accepted", "rejected", "inconclusive"):
            raise Invalid("unknown attempt status")
        fields(entry["costs"], " ".join(CATEGORIES))
        accepted += entry["status"] == "accepted"
        for key in CATEGORIES:
            total[key] += _number(entry["costs"][key])
    fully_loaded = sum(total.values())
    recurring = sum(total[k] for k in CATEGORIES if not k.startswith("allocated_"))
    return {"attempts": len(entries), "accepted": accepted, "costs": total,
            "fully_loaded_nanos": fully_loaded, "marginal_nanos": recurring,
            "fully_loaded_per_accepted": str(Fraction(fully_loaded, accepted)) if accepted else None,
            "marginal_per_accepted": str(Fraction(recurring, accepted)) if accepted else None}


def break_even(investment, baseline_per_accepted, candidate_per_accepted, maintenance, volume):
    investment, baseline_per_accepted, candidate_per_accepted, maintenance, volume = (
        _number(v) for v in (investment, baseline_per_accepted, candidate_per_accepted, maintenance, volume)
    )
    savings = volume * (baseline_per_accepted - candidate_per_accepted) - maintenance
    return {"monthly_savings_nanos": savings,
            "payback_months": str(Fraction(investment, savings)) if savings > 0 else None}


def sensitivity(baseline, candidate, *, investment, maintenance, volume):
    """Stress recurring unit economics using measured, categorized attempts."""
    investment, maintenance, volume = (_number(value) for value in (investment, maintenance, volume))
    baseline = summarize(baseline)
    candidate = summarize(candidate)
    if baseline["accepted"] == 0 or candidate["accepted"] == 0:
        return {"decision": "INCONCLUSIVE", "reason": "both variants need accepted outcomes"}
    base_unit = Fraction(baseline["marginal_per_accepted"])
    candidate_unit = Fraction(candidate["marginal_per_accepted"])
    extra_fallback = Fraction(candidate["costs"]["fallback"], candidate["accepted"])
    extra_compute = Fraction(candidate["costs"]["compute"], 4 * candidate["accepted"])
    scenarios = {
        "observed": (1, candidate_unit),
        "half_volume": (Fraction(1, 2), candidate_unit),
        "double_candidate_fallback_cost": (1, candidate_unit + extra_fallback),
        "candidate_compute_plus_25_percent": (1, candidate_unit + extra_compute),
    }
    outcomes = {}
    for name, (volume_factor, case_cost) in scenarios.items():
        unit_savings = volume_factor * (base_unit - case_cost)
        savings = volume * unit_savings - maintenance
        minimum_positive = minimum_payback = None
        if unit_savings > 0:
            minimum_positive = maintenance // unit_savings + 1
            minimum_payback = max(minimum_positive, ceil((maintenance + Fraction(investment, 6)) / unit_savings))
        outcomes[name] = {
            "monthly_savings_nanos": str(savings),
            "payback_months": str(Fraction(investment, 1) / savings) if savings > 0 else None,
            "minimum_monthly_volume_for_positive_savings": minimum_positive,
            "minimum_monthly_volume_for_six_month_payback": minimum_payback,
        }
    payback = outcomes["observed"]["payback_months"]
    passes = payback is not None and Fraction(payback) <= 6 and all(
        Fraction(result["monthly_savings_nanos"]) > 0 for result in outcomes.values()
    )
    return {"decision": "PASS" if passes else "FAIL", "scenarios": outcomes,
            "assumption": "constant acceptance and fallback cost per event; candidate-only stress"}
