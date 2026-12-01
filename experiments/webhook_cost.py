"""Account for measured webhook-run time separately from attributable costs."""
from fractions import Fraction

from distillanything.codec import Invalid
from distillanything.economics import CATEGORIES, _number
from distillanything.measurement import _cost


REFERENCE_RATE_SOURCE = "https://docs.github.com/en/billing/reference/actions-runner-pricing"
REFERENCE_RATE_CHECKED_DATE = "2026-11-30"
REFERENCE_NANOS_PER_MINUTE = {
    "actions_linux": 6_000_000,
    "actions_linux_arm": 5_000_000,
    "actions_macos": 62_000_000,
    "actions_windows": 10_000_000,
}
NS_PER_MINUTE = 60_000_000_000


def price_run(*, attempt_count, supported_accepted, setup_wall_ns, execution_wall_ns,
              verification_wall_ns, reference_sku=None, approved_costs=None):
    """Summarize one arm over all attempts and report cost gaps explicitly.

    Approved costs are aggregate observations using the same billed, zero, and
    rate forms as the measurement ledger. They cover the full run boundary,
    including any apportioned shared expense. The public rate estimate does not
    fill gaps in those observations or contribute to an evidenced total.
    """
    attempt_count = _number(attempt_count)
    supported_accepted = _number(supported_accepted)
    if not attempt_count or supported_accepted > attempt_count:
        raise Invalid("expected at least one attempt and at most that many supported acceptances")
    measured = {
        "setup": _number(setup_wall_ns),
        "execution": _number(execution_wall_ns),
        "verification": _number(verification_wall_ns),
    }
    approved_costs = {} if approved_costs is None else approved_costs
    if type(approved_costs) is not dict or not approved_costs.keys() <= set(CATEGORIES):
        raise Invalid("approved costs must be observations keyed by accounting category")
    costs = {name: _cost(approved_costs.get(name)) for name in CATEGORIES}
    known = sum((amount for amount, _ in costs.values() if amount is not None), Fraction(0))
    unknown = [name for name, (amount, _) in costs.items() if amount is None]
    status = "incomplete" if unknown else (
        "illustrative" if any(basis == "illustrative" for _, basis in costs.values()) else "measured"
    )

    reference = None
    if reference_sku is not None:
        if type(reference_sku) is not str or reference_sku not in REFERENCE_NANOS_PER_MINUTE:
            raise Invalid("unknown reference runner SKU")
        rate = REFERENCE_NANOS_PER_MINUTE[reference_sku]
        portions = {phase: Fraction(wall_ns * rate, NS_PER_MINUTE) for phase, wall_ns in measured.items()}
        prorated = sum(portions.values())
        reference = {
            "sku": reference_sku,
            "source": REFERENCE_RATE_SOURCE,
            "checked_date": REFERENCE_RATE_CHECKED_DATE,
            "nanodollars_per_minute": rate,
            "phase_nanos": {phase: str(amount) for phase, amount in portions.items()},
            "prorated_nanos": str(prorated),
            "prorated_nanos_per_accepted": str(prorated / supported_accepted) if supported_accepted else None,
            "scope": "measured setup, execution, and verification wall time at a public list rate",
            "basis": "continuous prorating for comparison, excluding billing rounding and all other costs",
        }

    return {
        "status": status,
        "attempt_count": attempt_count,
        "supported_accepted": supported_accepted,
        "timing_wall_ns": measured,
        "costs": {name: {"nanodollars": str(amount) if amount is not None else None, "basis": basis}
                  for name, (amount, basis) in costs.items()},
        "unknown_cost_categories": unknown,
        "known_subtotal_nanos": str(known) if len(unknown) < len(CATEGORIES) else None,
        "fully_loaded_nanos": str(known) if status == "measured" else None,
        "fully_loaded_nanos_per_accepted": (
            str(known / supported_accepted) if status == "measured" and supported_accepted else None
        ),
        "illustrative_total_nanos": str(known) if status == "illustrative" else None,
        "reference_compute_plus_verification": reference,
    }
