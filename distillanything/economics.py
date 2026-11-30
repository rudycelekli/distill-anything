"""Exact money accounting for externally collected run ledgers."""
from fractions import Fraction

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
