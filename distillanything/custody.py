"""Freeze and evaluate protected data in a reviewer-controlled checkout."""
import argparse
import hashlib
import platform
import sys
from pathlib import Path
from random import Random
from secrets import token_hex
from statistics import median
from time import perf_counter_ns
from unicodedata import unidata_version

from . import evaluate as evaluator
from .codec import MAX_REPORT, Invalid, decode, digest, encode, fields, is_digest, load, write_new
from .compiler import compile_plan
from .ir import MAX_ARGUMENT_LENGTH, pointer_tokens
from .oracle import make_oracle
from .qualification import VARIANTS, _collect, _pin, _policy, qualify
from .reference import load_reference, reference_digest, validate_outcome
from .runtime import _json_pointer_value

COHORTS = evaluator.PROTECTED_SPLITS
MIN_PUBLIC_CLUSTERS = 10
MIN_P95_CLUSTERS = 20


def _installed_source():
    modules = sorted(Path(__file__).parent.glob("*.py"))
    return digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in modules})


def _runtime_identity():
    return {"implementation": sys.implementation.name, "python": platform.python_version(),
            "platform": platform.system(), "machine": platform.machine(), "unicode": unidata_version}


def _evaluator_source():
    return hashlib.sha256(Path(evaluator.__file__).read_bytes()).hexdigest()


def _protected_suite(suite, workflow):
    evaluator.validate_suite(suite, workflow)
    if any(row["split"] not in COHORTS for row in suite["cases"]):
        raise Invalid("the protected suite may contain only holdout, shift, and safety cases")
    if not any(row["split"] == "holdout" and row["supported"] for row in suite["cases"]):
        raise Invalid("the protected suite needs supported holdout cases")


def _group_tokens(pointer):
    if type(pointer) is not str or not 1 <= len(pointer) <= MAX_ARGUMENT_LENGTH:
        raise Invalid("a nonempty JSON group pointer within the workflow limit is required")
    return pointer_tokens(pointer)


def _group_identity(parsed, tokens):
    if type(parsed) is dict:
        try:
            value = _json_pointer_value(parsed, tokens, expected_type=None)
        except Invalid:
            return None
        if type(value) is int or (type(value) is str and value.strip()):
            return value
    return None


def audit_json_groups(development, protected, *, group_pointer=None):
    """Find equivalent JSON objects assigned to different protected groups."""
    fields(development, "version workflow cases")
    workflow = development["workflow"]
    if type(workflow) is not str or not workflow:
        raise Invalid("a named workflow is required for the suite audit")
    evaluator.validate_suite(development, workflow)
    if any(case["split"] not in ("development", "regression") for case in development["cases"]):
        raise Invalid("the development suite may contain only development and regression cases")
    _protected_suite(protected, workflow)
    tokens = None if group_pointer is None else _group_tokens(group_pointer)

    first = {}
    conflicts = []
    counts = {}
    for source, suite in (("development", development), ("protected", protected)):
        counts[source] = {"json_objects": 0, "exact_text": 0}
        if tokens is not None:
            counts[source].update(group_identities=0, unknown_group_identities=0)
        for number, case in enumerate(suite["cases"], 1):
            value = case["input"]
            try:
                parsed = decode(value)
            except Invalid:
                parsed = None
            kind = "json_objects" if type(parsed) is dict else "exact_text"
            counts[source][kind] += 1
            signatures = [(kind, parsed if kind == "json_objects" else value)]
            if tokens is not None:
                identity = _group_identity(parsed, tokens)
                if identity is None:
                    if case["supported"]:
                        raise Invalid(f"missing or invalid JSON group identity at {source} row {number}")
                    counts[source]["unknown_group_identities"] += 1
                else:
                    counts[source]["group_identities"] += 1
                    signatures.append(("group_identity", identity))
            position = {"suite": source, "row": number}
            group = (case["split"], case["cluster"])
            for method, signature in signatures:
                key = (method, digest(signature))
                previous_group, previous_position = first.setdefault(key, (group, position))
                if source == "protected" and group != previous_group:
                    conflicts.append({"first": previous_position, "later": position, "comparison": method})
    return {"version": 1, "scope": "protected JSON input grouping audit", "counts": counts,
            "status": "overlap" if conflicts else "clear", "conflicts": conflicts}


def _valid_repeats(value):
    return type(value) is int and 1 <= value <= 25


def _reference_cases(suite, suite_sha256, repeats):
    fields(suite, "version workflow cases")
    if type(suite["workflow"]) is not str or not suite["workflow"]:
        raise Invalid("a named workflow is required for reference selection")
    evaluator.validate_suite(suite, suite["workflow"])
    _pin(suite, suite_sha256)
    cases = suite["cases"]
    if any(row["split"] not in ("development", "regression") for row in cases):
        raise Invalid("reference selection requires only development and regression cases")
    if not any(row["supported"] for row in cases) or not _valid_repeats(repeats):
        raise Invalid("reference selection needs supported cases and 1–25 repeats")
    return cases


def select_reference(suite, references, *, suite_sha256, repeats=7):
    """Rank a mapping of reviewer-approved digests to direct callables."""
    cases = _reference_cases(suite, suite_sha256, repeats)
    return _rank_references(cases, references, suite_sha256, repeats)


def _rank_references(cases, references, suite_sha256, repeats):
    if (type(references) is not dict or not 2 <= len(references) <= 8
            or any(not is_digest(pin) or not callable(reference) for pin, reference in references.items())):
        raise Invalid("reference selection needs 2 to 8 distinct pinned references")

    stats = {pin: {"matched_outputs": 0, "matched_refusals": 0} for pin in references}
    supported_samples = {pin: [] for pin in references}
    order = sorted(references)
    random = Random(103)
    for case in cases:
        outcome_samples = {pin: [] for pin in order}
        matched = dict.fromkeys(order, True)
        for cycle in range(repeats + 1):
            random.shuffle(order)
            for pin in order:
                start = perf_counter_ns()
                try:
                    outcome = references[pin](case["input"])
                except (Exception, SystemExit) as exc:
                    raise Invalid("reviewer reference failed during selection") from exc
                elapsed = max(1, perf_counter_ns() - start)
                validate_outcome(outcome)
                exact = evaluator._score(case, outcome)
                matched[pin] &= exact
                if cycle and case["supported"]:
                    outcome_samples[pin].append(elapsed)
        metric = "matched_outputs" if case["supported"] else "matched_refusals"
        for pin in order:
            stats[pin][metric] += matched[pin]
            if case["supported"]:
                supported_samples[pin].append(median(outcome_samples[pin]))
    eligible = []
    for pin, row in stats.items():
        row["supported_p95_ns"] = evaluator._p95(supported_samples[pin])
        row["eligible"] = row["matched_outputs"] + row["matched_refusals"] == len(cases)
        if row["eligible"]:
            eligible.append((row["supported_p95_ns"], pin))
    return {"version": 1, "scope": "development-only direct reference selection", "suite_sha256": suite_sha256,
            "runtime": _runtime_identity(), "repeats": repeats, "cases": len(cases),
            "supported_cases": sum(case["supported"] for case in cases), "references": stats,
            "selected_reference_sha256": min(eligible)[1] if eligible else None}


def _json_audit_binding(development, suite, group_pointer):
    audit = audit_json_groups(development, suite, group_pointer=group_pointer)
    if audit["status"] != "clear":
        raise Invalid("JSON input groups overlap; use audit-json-groups to locate the conflicts")
    binding = {"development_sha256": digest(development), "audit_sha256": digest(audit)}
    if group_pointer is not None:
        binding["group_pointer"] = group_pointer
    return binding


def _selected_reference(selection, selection_sha256, development, development_sha256):
    _pin(selection, selection_sha256)
    fields(selection, "version scope suite_sha256 runtime repeats cases supported_cases references selected_reference_sha256")
    cases = len(development["cases"])
    supported = sum(case["supported"] for case in development["cases"])
    if (type(selection["version"]) is not int or selection["version"] != 1
            or selection["scope"] != "development-only direct reference selection"
            or selection["suite_sha256"] != development_sha256 or selection["runtime"] != _runtime_identity()
            or type(selection["cases"]) is not int or selection["cases"] != cases
            or type(selection["supported_cases"]) is not int or selection["supported_cases"] != supported
            or not supported or not _valid_repeats(selection["repeats"])):
        raise Invalid("reference selection does not match the development suite or reviewer runtime")
    references = selection["references"]
    if type(references) is not dict or not 2 <= len(references) <= 8:
        raise Invalid("invalid reference selection arms")
    eligible = []
    for pin, row in references.items():
        fields(row, "matched_outputs matched_refusals eligible supported_p95_ns")
        outputs, refusals, timing = (row[key] for key in ("matched_outputs", "matched_refusals", "supported_p95_ns"))
        if (not is_digest(pin) or type(outputs) is not int or not 0 <= outputs <= supported
                or type(refusals) is not int or not 0 <= refusals <= cases - supported
                or type(timing) not in (int, float) or timing <= 0
                or row["eligible"] is not (outputs + refusals == cases)):
            raise Invalid("invalid reference selection arm")
        if row["eligible"]:
            eligible.append((timing, pin))
    if not eligible or selection["selected_reference_sha256"] != min(eligible)[1]:
        raise Invalid("reference selection lacks the lowest-p95 eligible winner")
    return selection["selected_reference_sha256"]


def freeze(artifact, suite, *, artifact_sha256, profile, repeats, oracle=None, reference_sha256=None,
           json_development_suite=None, json_group_pointer=None, reference_selection=None,
           reference_selection_sha256=None):
    """Return a private lock. Send only its SHA-256 through a trusted channel."""
    if not is_digest(artifact_sha256) or not _valid_repeats(repeats):
        raise Invalid("a trusted artifact SHA-256 and 1–25 repeats are required")
    if reference_sha256 is not None and not is_digest(reference_sha256):
        raise Invalid("invalid reviewer reference SHA-256")
    if (reference_selection is None) != (reference_selection_sha256 is None):
        raise Invalid("supply both a reference selection and its trusted SHA-256")
    if reference_selection is not None and (reference_sha256 is not None or json_development_suite is None):
        raise Invalid("a reference selection requires a development suite and supplies its own reference SHA-256")
    _, baseline = compile_plan(artifact, expected_sha256=artifact_sha256)
    _protected_suite(suite, baseline.name)
    if json_group_pointer is not None and json_development_suite is None:
        raise Invalid("a JSON group pointer requires a development suite at freeze")
    audit = {}
    if json_development_suite is not None:
        audit["json_group_audit"] = _json_audit_binding(json_development_suite, suite, json_group_pointer)
    if reference_selection is not None:
        reference_sha256 = _selected_reference(reference_selection, reference_selection_sha256, json_development_suite,
                                               audit["json_group_audit"]["development_sha256"])
        audit["reference_selection_sha256"] = reference_selection_sha256
    oracle = make_oracle("exact-json") if oracle is None else oracle
    baseline_sha256 = reference_sha256 or artifact["manifest"]["baseline_sha256"]
    policy = {"version": 1, "profile": profile, "artifact_sha256": artifact_sha256,
              "suite_sha256": digest(suite), "oracle_source_sha256": _evaluator_source(),
              "baseline_sha256": baseline_sha256, "oracle": oracle.identity}
    _policy(policy)
    return {"version": 1, "policy": policy, "package_source_sha256": _installed_source(),
            "baseline_kind": "reviewer_reference" if reference_sha256 else "embedded_original",
            "candidate_sha256": artifact["manifest"]["candidate_sha256"],
            "runtime": _runtime_identity(), "repeats": repeats, "public_commitment_nonce": token_hex(32), **audit}


def _lock(lock, lock_sha256):
    _pin(lock, lock_sha256)
    names = "version policy package_source_sha256 repeats public_commitment_nonce baseline_kind candidate_sha256"
    if type(lock) is dict and "runtime" in lock:
        names += " runtime"
    if type(lock) is dict and "json_group_audit" in lock:
        names += " json_group_audit"
    if type(lock) is dict and "reference_selection_sha256" in lock:
        names += " reference_selection_sha256"
    fields(lock, names)
    if "runtime" in lock:
        runtime = lock["runtime"]
        fields(runtime, "implementation python platform machine unicode")
        if any(type(value) is not str or not value for value in runtime.values()):
            raise Invalid("invalid reviewer runtime identity")
    if "json_group_audit" in lock:
        audit = lock["json_group_audit"]
        names = "development_sha256 audit_sha256"
        if type(audit) is dict and "group_pointer" in audit:
            names += " group_pointer"
            _group_tokens(audit["group_pointer"])
        fields(audit, names)
        if not all(is_digest(audit[key]) for key in ("development_sha256", "audit_sha256")):
            raise Invalid("invalid JSON group audit commitment")
    if (type(lock["version"]) is not int or lock["version"] != 1 or not _valid_repeats(lock["repeats"])
            or lock["baseline_kind"] not in ("reviewer_reference", "embedded_original")
            or not all(is_digest(lock[key]) for key in ("package_source_sha256", "public_commitment_nonce",
                                                       "candidate_sha256"))):
        raise Invalid("invalid reviewer lock")
    policy = lock["policy"]
    _policy(policy)
    if not is_digest(policy.get("baseline_sha256")):
        raise Invalid("reviewer lock requires a baseline commitment")
    if "reference_selection_sha256" in lock and (not is_digest(lock["reference_selection_sha256"])
                                                 or lock["baseline_kind"] != "reviewer_reference"
                                                 or "json_group_audit" not in lock):
        raise Invalid("invalid reviewer lock reference selection")
    return policy


def evaluate_protected(artifact, suite, lock, *, lock_sha256, oracle=None,
                       reference=None, reference_sha256=None, reference_path=None, json_development_suite=None):
    """Run one frozen protocol. The resulting report belongs in private storage."""
    policy = _lock(lock, lock_sha256)
    if _installed_source() != lock["package_source_sha256"] or _evaluator_source() != policy["oracle_source_sha256"]:
        raise Invalid("installed evaluator source does not match the reviewer lock")
    if "runtime" in lock and _runtime_identity() != lock["runtime"]:
        raise Invalid("evaluation runtime does not match the reviewer lock")
    _, baseline = compile_plan(artifact, expected_sha256=policy["artifact_sha256"])
    _protected_suite(suite, baseline.name)
    _pin(suite, policy["suite_sha256"])
    audit = lock.get("json_group_audit")
    if (audit is None) != (json_development_suite is None):
        raise Invalid("the development JSON suite must be supplied at both freeze and evaluation")
    if audit is not None:
        if digest(json_development_suite) != audit["development_sha256"]:
            raise Invalid("development JSON suite does not match the reviewer lock")
        if _json_audit_binding(json_development_suite, suite, audit.get("group_pointer")) != audit:
            raise Invalid("JSON group audit does not match the reviewer lock")
    oracle = make_oracle(policy["oracle"]["name"]) if oracle is None else oracle
    if oracle.identity != policy["oracle"]:
        raise Invalid("installed oracle does not match the reviewer lock")
    if reference_path is not None:
        if reference is not None or reference_sha256 is not None:
            raise Invalid("supply either a reviewed source file or an SDK reference")
        if lock["baseline_kind"] != "reviewer_reference":
            raise Invalid("reviewer reference was not declared when freezing the suite")
        reference_sha256 = policy["baseline_sha256"]
        reference = load_reference(reference_path, reference_sha256, validate=False)
    if lock["baseline_kind"] == "reviewer_reference":
        if not callable(reference) or reference_sha256 != policy["baseline_sha256"]:
            raise Invalid("supply the approved reviewer reference and its locked source commitment")
        reference_options = {"reference": reference, "reference_sha256": reference_sha256}
    else:
        if reference is not None or reference_sha256 is not None:
            raise Invalid("reviewer reference was not declared when freezing the suite")
        reference_options = {}
    report = evaluator.evaluate(artifact, suite, repeats=lock["repeats"], oracle=oracle, **reference_options)
    _bound_report(lock, report, policy)
    return report


def _bound_report(lock, report, policy):
    rows = _collect(report, policy)
    identities = report.get("variant_hashes")
    if (type(identities) is not dict or report["repeats"] != lock["repeats"]
            or identities.get("candidate") != lock["candidate_sha256"]
            or any(split not in COHORTS for split in rows)):
        raise Invalid("private report does not match the locked run protocol")
    if "runtime" in lock:
        host = {key: lock["runtime"][key] for key in ("platform", "python", "machine")}
        if report.get("host") != host:
            raise Invalid("private report host does not match the locked runtime")
    if not any(row["supported"] for row in rows["holdout"]):
        raise Invalid("private report lacks supported holdout evidence")
    if report.get("decision") not in ("REJECT", "INCONCLUSIVE"):
        raise Invalid("invalid private evaluation disposition")
    return rows


def _aggregate(rows, *, include_p95):
    clusters = len({row["cluster"] for row in rows})
    if clusters < MIN_PUBLIC_CLUSTERS:
        return {"suppressed": True}
    samples = {name: [median(row["runs"][name]["samples_ns"]) for row in rows] for name in VARIANTS}
    aggregate = {"cases": len(rows), "accepted": {
        name: sum(row["runs"][name]["accepted"] for row in rows) for name in VARIANTS
    }, "median_case_latency_ns": {name: median(values) for name, values in samples.items()}}
    if include_p95:
        aggregate["p95_case_latency_ns"] = (
            {name: evaluator._p95(values) for name, values in samples.items()}
            if clusters >= MIN_P95_CLUSTERS else {"suppressed": True}
        )
    return aggregate


def export_receipt(lock, report, *, lock_sha256, report_sha256, include_p95=False):
    """Project a separately pinned private report into publication-safe aggregate fields."""
    policy = _lock(lock, lock_sha256)
    _pin(report, report_sha256)
    rows = _bound_report(lock, report, policy)
    cohorts = {
        split: {"supported": _aggregate([row for row in rows[split] if row["supported"]], include_p95=include_p95),
                "unsupported": _aggregate([row for row in rows[split] if not row["supported"]], include_p95=include_p95)}
        for split in COHORTS
    }
    return {"version": 3 if include_p95 else 2, "kind": "protected-holdout-aggregate",
            "custody": "requires external reviewer attribution",
            "lock_sha256": lock_sha256, "artifact_sha256": policy["artifact_sha256"],
            "private_report_commitment": digest({"domain": "distill-holdout-public-v1",
                                                 "nonce": lock["public_commitment_nonce"],
                                                 "report_sha256": report_sha256}),
            "profile": policy["profile"], "baseline_kind": lock["baseline_kind"],
            "repeats": lock["repeats"],
            "minimum_public_clusters": MIN_PUBLIC_CLUSTERS, "cohorts": cohorts,
            **({"minimum_p95_clusters": MIN_P95_CLUSTERS} if include_p95 else {})}


def review_record(lock, report, ledger, *, lock_sha256, report_sha256, reviewer, decision):
    """Bind a custodian's explicit decision without generating a signature."""
    policy = _lock(lock, lock_sha256)
    _pin(report, report_sha256)
    _bound_report(lock, report, policy)
    if type(reviewer) is not str or not reviewer.strip() or decision not in ("APPROVE", "REJECT"):
        raise Invalid("an explicit reviewer identity and disposition are required")
    policy_sha256 = digest(policy)
    qualify(report, policy, policy_sha256=policy_sha256, ledger=ledger)
    return {"version": 1, "reviewer": reviewer.strip(), "decision": decision,
            "policy_sha256": policy_sha256, "report_sha256": report_sha256,
            "ledger_sha256": digest(ledger)}


def qualify_protected(lock, report, ledger, review, *, lock_sha256, report_sha256, review_sha256):
    """Apply the locked policy and the separately pinned reviewer decision."""
    policy = _lock(lock, lock_sha256)
    _pin(report, report_sha256)
    _bound_report(lock, report, policy)
    return qualify(report, policy, policy_sha256=digest(policy), ledger=ledger,
                   review=review, review_sha256=review_sha256)


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    command = commands.add_parser("hash-reference", help="hash the raw bytes of a reviewed Python reference")
    command.add_argument("reference")
    command = commands.add_parser("audit-json-groups", help="check JSON payload overlap before freezing a holdout")
    command.add_argument("development")
    command.add_argument("protected")
    command.add_argument("--group-pointer", help="JSON Pointer to a stable string or integer entity ID")
    command.add_argument("-o", "--output", required=True)
    command = commands.add_parser("select-reference", help="rank pinned direct controls on labeled development cases")
    command.add_argument("suite")
    command.add_argument("--suite-sha256", required=True)
    command.add_argument("--reference", action="append", nargs=2, metavar=("PATH", "SHA256"), required=True)
    command.add_argument("--repeats", type=int, default=7)
    command.add_argument("-o", "--output", required=True)
    command = commands.add_parser("freeze", help="write a private reviewer lock")
    command.add_argument("artifact")
    command.add_argument("suite")
    command.add_argument("--artifact-sha256", required=True)
    baseline = command.add_mutually_exclusive_group()
    baseline.add_argument("--reference-sha256", help="reviewer-approved SHA-256 of the direct reference")
    baseline.add_argument("--reference-selection", help="use the winner from this development selection receipt")
    command.add_argument("--reference-selection-sha256", help="trusted SHA-256 of the development selection receipt")
    command.add_argument("--json-development-suite", help="require a clear JSON group audit against this suite")
    command.add_argument("--json-group-pointer", help="also audit stable IDs at this JSON Pointer")
    command.add_argument("--profile", choices=("mvp", "v1"), default="mvp")
    command.add_argument("--repeats", type=int, default=7)
    command.add_argument("--oracle", choices=("exact-json", "verify-anything"), default="exact-json")
    command.add_argument("-o", "--output", required=True)
    command = commands.add_parser("evaluate", help="write a private evaluation report")
    command.add_argument("artifact")
    command.add_argument("suite")
    command.add_argument("lock")
    command.add_argument("--lock-sha256", required=True)
    command.add_argument("--reference", help="reviewer-approved Python source with run(text)")
    command.add_argument("--json-development-suite", help="development suite required by the locked audit")
    command.add_argument("-o", "--output", required=True)
    for action, help_text in (("export", "write the aggregate public receipt"),
                              ("review", "bind a reviewer's explicit decision to the private packet"),
                              ("qualify", "apply the locked policy and reviewer decision")):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("lock")
        command.add_argument("report")
        command.add_argument("--lock-sha256", required=True)
        command.add_argument("--report-sha256", required=True)
        command.add_argument("-o", "--output", required=True)
        if action == "export":
            command.add_argument("--include-p95", action="store_true", help="include tail latency for eligible cohorts")
        if action in ("review", "qualify"):
            command.add_argument("ledger")
        if action == "qualify":
            command.add_argument("review")
            command.add_argument("--review-sha256", required=True)
        if action == "review":
            command.add_argument("--reviewer", required=True)
            command.add_argument("--decision", required=True, choices=("APPROVE", "REJECT"))
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        development = None
        if args.action in ("freeze", "evaluate") and args.json_development_suite is not None:
            development = load(args.json_development_suite, limit=MAX_REPORT)
            fields(development, "version workflow cases")
        if args.action == "hash-reference":
            sys.stdout.buffer.write(encode({"reference_sha256": reference_digest(args.reference)}) + b"\n")
            return 0
        if args.action == "select-reference":
            pins = {pin for _, pin in args.reference}
            if len(pins) != len(args.reference) or not 2 <= len(pins) <= 8 or not all(map(is_digest, pins)):
                raise Invalid("reference selection needs 2 to 8 distinct pinned references")
            suite = load(args.suite, limit=MAX_REPORT)
            cases = _reference_cases(suite, args.suite_sha256, args.repeats)
            references = {pin: load_reference(path, pin, validate=False) for path, pin in args.reference}
            document = _rank_references(cases, references, args.suite_sha256, args.repeats)
        elif args.action == "audit-json-groups":
            document = audit_json_groups(load(args.development, limit=MAX_REPORT), load(args.protected, limit=MAX_REPORT),
                                         group_pointer=args.group_pointer)
        elif args.action == "freeze":
            selection = None
            if args.reference_selection is not None:
                selection = load(args.reference_selection)
                if type(selection) is not dict:
                    raise Invalid("invalid reference selection receipt")
            document = freeze(load(args.artifact), load(args.suite, limit=MAX_REPORT), artifact_sha256=args.artifact_sha256,
                              profile=args.profile, repeats=args.repeats, oracle=make_oracle(args.oracle),
                              reference_sha256=args.reference_sha256, json_development_suite=development,
                              json_group_pointer=args.json_group_pointer, reference_selection=selection,
                              reference_selection_sha256=args.reference_selection_sha256)
        elif args.action == "evaluate":
            document = evaluate_protected(load(args.artifact), load(args.suite, limit=MAX_REPORT), load(args.lock),
                                          lock_sha256=args.lock_sha256, reference_path=args.reference,
                                          json_development_suite=development)
        else:
            action = export_receipt
            extra = {}
            if args.action == "export":
                extra = {"include_p95": args.include_p95}
            elif args.action == "review":
                action = review_record
                extra = {"ledger": load(args.ledger, limit=MAX_REPORT), "reviewer": args.reviewer,
                         "decision": args.decision}
            elif args.action == "qualify":
                action = qualify_protected
                extra = {"ledger": load(args.ledger, limit=MAX_REPORT), "review": load(args.review),
                         "review_sha256": args.review_sha256}
            document = action(load(args.lock), load(args.report, limit=MAX_REPORT),
                              lock_sha256=args.lock_sha256, report_sha256=args.report_sha256, **extra)
        write_new(args.output, document)
        keys = {"select-reference": "selection_sha256", "audit-json-groups": "audit_sha256",
                "freeze": "lock_sha256", "evaluate": "report_sha256",
                "export": "receipt_sha256", "review": "review_sha256", "qualify": "decision_sha256"}
        key = keys[args.action]
        sys.stdout.buffer.write(encode({key: digest(document)}) + b"\n")
    except Invalid as exc:
        sys.stderr.buffer.write(encode({"status": "error", "reason": str(exc)}) + b"\n")
        return 2
    except OSError:
        sys.stderr.buffer.write(encode({"status": "error", "reason": "unable to read or write reviewer evidence"}) + b"\n")
        return 2
    if args.action == "qualify":
        return {"ACCEPT": 0, "INCONCLUSIVE": 3, "REJECT": 4}[document["decision"]]
    if args.action == "audit-json-groups":
        return 4 if document["status"] == "overlap" else 0
    if args.action == "select-reference":
        return 0 if document["selected_reference_sha256"] is not None else 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
