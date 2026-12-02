"""Convert attributable cost observations into a qualification ledger."""
from collections import Counter
from fractions import Fraction

from .codec import Invalid, digest, fields, is_digest
from .economics import CATEGORIES, _number
from .evaluate import METHOD

_VARIANTS = ("baseline", "candidate")
_VERDICTS = ("ACCEPTED", "REJECTED", "INCONCLUSIVE")
_TIMING_CATEGORIES = {"compute": "samples_ns", "verification": "verification_samples_ns"}


def _hash(value):
    if not is_digest(value):
        raise Invalid("cost records require evidence SHA-256 commitments")
    return value


def _pinned(value, expected):
    if digest(value) != _hash(expected):
        raise Invalid("cost evidence does not match the supplied commitment")


def _cost(item):
    """Return exact USD nanodollars and the source class."""
    if item is None:
        return None, "unknown"
    if type(item) is not dict:
        raise Invalid("invalid cost observation")
    kind = item.get("kind")
    if kind == "billed":
        fields(item, "kind nanodollars evidence_sha256")
        _hash(item["evidence_sha256"])
        return Fraction(_number(item["nanodollars"])), "measured"
    if kind == "zero":
        fields(item, "kind evidence_sha256")
        _hash(item["evidence_sha256"])
        return Fraction(0), "measured"
    if kind == "rate":
        fields(item, "kind unit quantity nanodollars_per_unit rate_basis usage_sha256 rate_sha256")
        _hash(item["usage_sha256"])
        _hash(item["rate_sha256"])
        if (type(item["unit"]) is not str or not item["unit"].strip()
                or len(item["unit"]) > 64 or item["rate_basis"] not in ("contracted", "reference")):
            raise Invalid("cost rate requires a named unit and an explicit rate basis")
        rate = item["nanodollars_per_unit"]
        if type(rate) is not dict:
            raise Invalid("rate must be an exact numerator and denominator")
        fields(rate, "numerator denominator")
        denominator = _number(rate["denominator"])
        if denominator == 0:
            raise Invalid("rate denominator must be positive")
        return (Fraction(_number(item["quantity"]) * _number(rate["numerator"]), denominator),
                "measured" if item["rate_basis"] == "contracted" else "illustrative")
    raise Invalid("unknown cost observation kind")


def _holdout(report):
    if (type(report) is not dict or type(report.get("version")) is not int
            or report["version"] != 1 or report.get("method") != METHOD):
        raise Invalid("unsupported paired report")
    repeats, rows = report.get("repeats"), report.get("rows")
    if (type(repeats) is not int or not 1 <= repeats <= 25
            or type(rows) is not list or not 1 <= len(rows) <= 2_000):
        raise Invalid("invalid paired attempts")
    holdout, seen = {}, set()
    for row in rows:
        if type(row) is not dict or type(row.get("id")) is not str or not row["id"] or row["id"] in seen:
            raise Invalid("invalid or duplicate report case identity")
        case_id = row["id"]
        seen.add(case_id)
        if row.get("split") != "holdout":
            continue
        if type(row.get("supported")) is not bool or type(row.get("runs")) is not dict:
            raise Invalid("invalid holdout case")
        holdout[case_id] = row
        for variant in _VARIANTS:
            run = row["runs"].get(variant)
            if type(run) is not dict or type(run.get("accepted")) is not bool:
                raise Invalid("holdout case lacks paired oracle outcomes")
            receipts = run.get("oracle_receipts")
            if type(receipts) is not list or len(receipts) != repeats:
                raise Invalid("holdout case lacks per-repeat oracle receipts")
            for receipt in receipts:
                fields(receipt, "verdict code evidence_sha256")
                _hash(receipt["evidence_sha256"])
                if (receipt["verdict"] not in _VERDICTS or type(receipt["code"]) is not str
                        or not receipt["code"]):
                    raise Invalid("invalid oracle verdict")
            if run["accepted"] != all(receipt["verdict"] == "ACCEPTED" for receipt in receipts):
                raise Invalid("paired outcome disagrees with oracle receipts")
    if not holdout:
        raise Invalid("paired report contains no holdout cases")
    return holdout, repeats


def _integer_costs(amounts):
    """Round positive subtotals by largest remainder, preserving the rounded total."""
    floor = {key: amount.numerator // amount.denominator for key, amount in amounts.items()}
    total = sum(amounts.values())
    target = int(total + Fraction(1, 2))
    by_remainder = sorted(floor, key=lambda key: (floor[key] - amounts[key], key))
    for key in by_remainder[:target - sum(floor.values())]:
        floor[key] += 1
    return floor


def _apply_timing_rates(attempts, holdout, report_sha256, rates, rates_sha256, repeats):
    _pinned(rates, rates_sha256)
    fields(rates, "version baseline candidate")
    if type(rates["version"]) is not int or rates["version"] != 1:
        raise Invalid("unsupported timing rate document version")
    for variant in _VARIANTS:
        fields(rates[variant], "compute verification")
        for category, source in _TIMING_CATEGORIES.items():
            rate = rates[variant][category]
            if rate is None:
                continue
            fields(rate, "nanodollars_per_unit rate_basis rate_sha256")
            template = {"kind": "rate", "unit": "nanosecond", **rate}
            _cost({**template, "quantity": 1, "usage_sha256": report_sha256})
            for case_id, case in holdout.items():
                durations = case["runs"][variant].get(source)
                if (type(durations) is not list or len(durations) != repeats
                        or any(type(duration) is not int or duration <= 0 for duration in durations)):
                    raise Invalid("report lacks complete timing samples for a requested cost category")
                for index, quantity in enumerate(durations):
                    usage = digest({"report_sha256": report_sha256, "case": case_id, "variant": variant,
                                    "repeat": index + 1, "series": source, "quantity_ns": quantity})
                    attempts[case_id][variant][index]["costs"][category] = {
                        **template, "quantity": quantity, "usage_sha256": usage,
                    }


def _apply_zero_costs(attempts, report_sha256, declarations, declarations_sha256):
    _pinned(declarations, declarations_sha256)
    fields(declarations, "version report_sha256 baseline candidate")
    if (type(declarations["version"]) is not int or declarations["version"] != 1
            or declarations["report_sha256"] != report_sha256):
        raise Invalid("zero-cost declarations belong to a different paired report")
    for variant in _VARIANTS:
        categories = declarations[variant]
        if type(categories) is not dict or not categories.keys() <= set(CATEGORIES):
            raise Invalid("zero-cost declarations must identify recognized per-attempt categories")
        for category, receipt in categories.items():
            zero = {"kind": "zero", "evidence_sha256": _hash(receipt)}
            for pair in attempts.values():
                for attempt in pair[variant]:
                    if attempt["costs"][category] is not None:
                        raise Invalid("a cost category cannot be timed and declared zero for the same arm")
                    attempt["costs"][category] = zero.copy()


def cost_template(report, *, report_sha256, timing_rates=None, timing_rates_sha256=None,
                  zero_costs=None, zero_costs_sha256=None):
    """Create observations for every attempt, optionally pricing timings and recording evidenced zeros."""
    if (timing_rates is None) != (timing_rates_sha256 is None):
        raise Invalid("supply both the timing rates and their trusted commitment")
    if (zero_costs is None) != (zero_costs_sha256 is None):
        raise Invalid("supply both the zero-cost declarations and their trusted commitment")
    _pinned(report, report_sha256)
    holdout, repeats = _holdout(report)
    attempts = {
        case_id: {
            variant: [{"oracle_evidence_sha256": receipt["evidence_sha256"],
                       "costs": dict.fromkeys(CATEGORIES)}
                      for receipt in case["runs"][variant]["oracle_receipts"]]
            for variant in _VARIANTS
        }
        for case_id, case in holdout.items()
    }
    if timing_rates is not None:
        _apply_timing_rates(attempts, holdout, report_sha256, timing_rates, timing_rates_sha256, repeats)
    if zero_costs is not None:
        _apply_zero_costs(attempts, report_sha256, zero_costs, zero_costs_sha256)
    return {"version": 1, "report_sha256": report_sha256, "attempts": attempts, "allocations": []}


def build_ledger(report, observations, *, report_sha256, observations_sha256, coverage_only=False):
    """Validate pinned costs and build a paired ledger or report aggregate coverage."""
    _pinned(report, report_sha256)
    _pinned(observations, observations_sha256)
    fields(observations, "version report_sha256 attempts allocations")
    if (type(observations["version"]) is not int or observations["version"] != 1
            or observations["report_sha256"] != report_sha256):
        raise Invalid("cost observations belong to a different paired report")
    holdout, repeats = _holdout(report)
    attempts = observations["attempts"]
    if type(attempts) is not dict or attempts.keys() != holdout.keys():
        raise Invalid("cost observations must cover every holdout case")
    known = {} if coverage_only else dict.fromkeys(
        ((case_id, variant, category) for case_id in sorted(holdout)
         for variant in _VARIANTS for category in CATEGORIES), Fraction(0))
    unknown = set()
    basis_counts = Counter()
    coverage = {
        variant: {category: {"attempts": Counter(), "allocation_shares": Counter(), "cases_with_unknown": 0}
                  for category in CATEGORIES}
        for variant in _VARIANTS
    } if coverage_only else None

    def record(key, amount, basis, source):
        if amount is None:
            unknown.add(key)
        elif coverage is None:
            known[key] += amount
        basis_counts[basis] += 1
        if coverage is not None:
            _, variant, category = key
            coverage[variant][category][source][basis] += 1

    for case_id, case in holdout.items():
        pair = attempts[case_id]
        fields(pair, "baseline candidate")
        for variant in _VARIANTS:
            variant_attempts = pair[variant]
            if type(variant_attempts) is not list or len(variant_attempts) != repeats:
                raise Invalid("cost evidence must cover every observed repeat")
            receipts = case["runs"][variant]["oracle_receipts"]
            for attempt, receipt in zip(variant_attempts, receipts, strict=True):
                fields(attempt, "oracle_evidence_sha256 costs")
                if attempt["oracle_evidence_sha256"] != receipt["evidence_sha256"]:
                    raise Invalid("cost attempt is not bound to its oracle receipt")
                fields(attempt["costs"], " ".join(CATEGORIES))
                for category, item in attempt["costs"].items():
                    record((case_id, variant, category), *_cost(item), "attempts")

    allocations = observations["allocations"]
    if type(allocations) is not list or len(allocations) > 500:
        raise Invalid("invalid shared cost allocations")
    for allocation in allocations:
        fields(allocation, "variant category weights observation allocation_sha256")
        _hash(allocation["allocation_sha256"])
        variant, category, weights = (allocation[key] for key in ("variant", "category", "weights"))
        if (variant not in _VARIANTS or category not in CATEGORIES or type(weights) is not dict
                or not weights or not weights.keys() <= holdout.keys()
                or any(_number(weight) == 0 for weight in weights.values())):
            raise Invalid("shared cost allocation is outside the paired holdout")
        amount, basis = _cost(allocation["observation"])
        weight_total = sum(weights.values())
        for case_id, weight in weights.items():
            share = amount * Fraction(weight, weight_total) if amount is not None else None
            record((case_id, variant, category), share, basis, "allocation_shares")

    status = "incomplete" if unknown else ("illustrative" if basis_counts["illustrative"] else "measured")
    if coverage is not None:
        for _, variant, category in unknown:
            coverage[variant][category]["cases_with_unknown"] += 1
        return {"version": 1, "scope": "paired cost evidence coverage", "status": status,
                "holdout_cases": len(holdout), "repeats": repeats, "coverage": coverage}

    rounded = {}
    accepted, known_totals = {}, {}
    for variant in _VARIANTS:
        accepted[variant] = sum(case["supported"] and case["runs"][variant]["accepted"]
                                for case in holdout.values())
        known_totals[variant] = {}
        for category in CATEGORIES:
            column = {key: amount for key, amount in known.items() if key[1:] == (variant, category)}
            public = _integer_costs(column)
            known_totals[variant][category] = sum(public.values())
            rounded.update(public)

    ledger = None
    if not unknown:
        ledger = {"version": 1, "report_sha256": report_sha256, "basis": status,
                  "cases": {case_id: {variant: {
                      "evidence_sha256": digest({"observations_sha256": observations_sha256,
                                                 "case": case_id, "variant": variant}),
                      "costs": {category: rounded[case_id, variant, category] for category in CATEGORIES}}
                      for variant in _VARIANTS} for case_id in sorted(holdout)}}

    return {
        "version": 1, "report_sha256": report_sha256, "observations_sha256": observations_sha256,
        "status": status,
        "holdout_cases": len(holdout), "repeats": repeats, "accepted": accepted,
        "known_subtotal_nanos": known_totals, "source_counts": dict(sorted(basis_counts.items())),
        "missing": [{"case": case, "variant": variant, "category": category}
                    for case, variant, category in sorted(unknown)],
        "ledger": ledger,
    }
