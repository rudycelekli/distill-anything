"""Deterministic exact-label regression checks for compiled artifacts."""
from .codec import Invalid, digest
from .compiler import compile_plan, prepare_plan
from .evaluate import _score, validate_suite


def check_suite(artifact, suite, *, artifact_sha256=None, suite_sha256=None, trace=None):
    """Execute the compiled plan once per label and report exact matches."""
    candidate, baseline = compile_plan(artifact, expected_sha256=artifact_sha256, trace=trace)
    validate_suite(suite, baseline.name)
    actual_suite_sha256 = digest(suite)
    if suite_sha256 is not None and suite_sha256 != actual_suite_sha256:
        raise Invalid("suite does not match expected SHA-256")
    run = prepare_plan(candidate, baseline)
    checks = []
    for case in suite["cases"]:
        outcome = run(case["input"])
        checks.append({"case": case["id"], "status": outcome.status,
                       "matched": _score(case, outcome), "fallback": outcome.fallback})
    matched = sum(check["matched"] for check in checks)
    return {"version": 1, "scope": "exact checks on supplied labels",
            "status": "match" if matched == len(checks) else "mismatch",
            "artifact_sha256": artifact["sha256"], "suite_sha256": actual_suite_sha256,
            "matched": matched, "checks": checks}


def summarize_checks(report, suite):
    """Summarize a checked suite without case IDs, values, or commitments."""
    matched_outputs = matched_refusals = 0
    for case, result in zip(suite["cases"], report["checks"], strict=True):
        if result["matched"]:
            matched_outputs += case["supported"]
            matched_refusals += not case["supported"]
    return {"status": report["status"], "examples": len(report["checks"]),
            "matched_outputs": matched_outputs, "matched_refusals": matched_refusals}
