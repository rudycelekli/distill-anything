"""Decision-path and evidence-boundary regression tests."""
import unittest
from copy import deepcopy

from distillanything.codec import Invalid, digest
from distillanything.drift import compare_windows
from distillanything.economics import CATEGORIES, sensitivity
from distillanything.evaluate import METHOD, evaluate, validate_suite
from distillanything.compiler import compile_workflow, prepare_artifact, run
from distillanything.oracle import OracleDecision
from distillanything.qualification import qualify
from distillanything.runtime import capture
from examples.benchmark import make_suite, workflow


IDENTITY = {"name": "verify-anything", "adapter_version": 1,
            "engine_version": "0.1.0a1", "contract_sha256": "c" * 64}


def mark(run, verdict):
    run["accepted"] = verdict == "ACCEPTED"
    run["oracle_receipts"][0]["verdict"] = verdict


def case(ident, split, supported=True, critical=False):
    return {"id": ident, "cluster": ident, "split": split, "supported": supported, "critical": critical,
            "input_sha256": digest(ident),
            "runs": {name: {"accepted": True, "fallback_count": 0, "samples_ns": [duration],
                            "oracle_receipts": [{"verdict": "ACCEPTED", "code": "matched",
                                                 "evidence_sha256": "e" * 64}]}
                     for name, duration in (("baseline", 600), ("candidate", 100))}}


class QualificationTest(unittest.TestCase):
    def setUp(self):
        self.policy = {"version": 1, "profile": "v1", "artifact_sha256": "a" * 64,
                       "suite_sha256": "b" * 64, "oracle_source_sha256": "c" * 64, "oracle": IDENTITY}
        self.report = {**{k: self.policy[k] for k in ("version", "artifact_sha256", "suite_sha256",
                                                      "oracle_source_sha256", "oracle")},
                       "method": METHOD, "timing_scope": "test", "host": {"platform": "test"}, "rollback_sha256": "d" * 64, "repeats": 1,
                       "rows": [case(f"{split}-{i}", split) for split in ("holdout", "shift")
                                for i in range(149)] + [case("unsupported", "safety", False, True),
                                                         case("costly_refusal", "holdout", False)]}
        def cost(amount):
            return {"evidence_sha256": "f" * 64, "costs": dict.fromkeys(CATEGORIES, 0) | {"tools": amount}}
        self.ledger = {"version": 1, "basis": "measured", "report_sha256": digest(self.report),
                       "cases": {row["id"]: {"baseline": cost(60), "candidate": cost(10)}
                                 for row in self.report["rows"] if row["split"] == "holdout"}}
        self.review = {"version": 1, "reviewer": "test-reviewer", "decision": "APPROVE",
                       "policy_sha256": digest(self.policy), "report_sha256": digest(self.report),
                       "ledger_sha256": digest(self.ledger)}

    def test_accept_requires_all_pinned_inputs(self):
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy),
                         ledger=self.ledger, review=self.review, review_sha256=digest(self.review))
        self.assertEqual(result["decision"], "ACCEPT")
        self.assertEqual(result["economics"]["ratio"], "6")
        self.assertEqual(result["economics"]["ratio_lcb95"], "6")
        self.assertEqual(result["economics"]["candidate"]["fully_loaded_nanos"], 1500)
        self.assertEqual(result["economics"]["candidate"]["accepted"], 149)
        self.assertLess(result["quality"]["holdout"]["delta_lcb95"], 0)

    def test_missing_economics_and_review_are_inconclusive(self):
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy))
        self.assertEqual(result["decision"], "INCONCLUSIVE")
        self.assertIn("independent review", result["outstanding"])

    def test_illustrative_costs_cannot_qualify(self):
        self.ledger["basis"] = "illustrative"
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy), ledger=self.ledger)
        self.assertEqual(result["decision"], "INCONCLUSIVE")
        self.assertIn("measured fully loaded cost ratio", result["outstanding"])

    def test_fast_refusals_cannot_hide_supported_holdout_p95_regression(self):
        slow = self.report["rows"][:8]
        for row in slow:
            row["runs"]["candidate"]["samples_ns"] = [720]
        for index in range(20):
            ignored = case(f"fast-refusal-{index}", "holdout", supported=False)
            self.report["rows"].append(ignored)
            self.ledger["cases"][ignored["id"]] = self.ledger["cases"]["costly_refusal"]
        report_hash = self.ledger["report_sha256"] = digest(self.report)
        self.review.update(report_sha256=report_hash, ledger_sha256=digest(self.ledger))
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy),
                         ledger=self.ledger, review=self.review, review_sha256=digest(self.review))
        self.assertEqual(result["decision"], "REJECT")
        self.assertEqual(result["failed"], ["supported holdout p95 latency"])
        timing = result["timing"]
        self.assertEqual(timing["cases"], 170)
        self.assertEqual(timing["p95_speedup"], 6)
        self.assertEqual(timing["supported"]["baseline"]["p95_ns"], 600)
        self.assertEqual(timing["supported"]["candidate"]["p95_ns"], 720)
        self.assertEqual(timing["unsupported"]["p95_speedup"], 6)

    def test_slow_refusals_still_count_in_mixed_holdout_latency(self):
        for index in range(20):
            row = case(f"slow-refusal-{index}", "holdout", supported=False)
            row["runs"]["candidate"]["samples_ns"] = [900]
            self.report["rows"].append(row)
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy))
        self.assertEqual(result["failed"], ["holdout p95 latency"])
        self.assertEqual(result["timing"]["supported"]["p95_speedup"], 6)
        self.assertEqual(result["timing"]["unsupported"]["candidate"]["p95_ns"], 900)

    def test_review_pin_and_coverage_are_mandatory(self):
        with self.assertRaises(Invalid):
            qualify(self.report, self.policy, policy_sha256="0" * 64)
        with self.assertRaises(Invalid):
            qualify(self.report, self.policy, policy_sha256=digest(self.policy), ledger=self.ledger,
                    review=self.review, review_sha256="0" * 64)
        del self.ledger["cases"]["costly_refusal"]
        with self.assertRaises(Invalid):
            qualify(self.report, self.policy, policy_sha256=digest(self.policy), ledger=self.ledger)

    def test_report_cannot_disagree_with_receipts(self):
        self.report["rows"][0]["runs"]["candidate"]["accepted"] = False
        with self.assertRaises(Invalid):
            qualify(self.report, self.policy, policy_sha256=digest(self.policy))

    def test_report_rejects_duplicate_protected_input_commitments(self):
        first, second = self.report["rows"][:2]
        second["input_sha256"] = first["input_sha256"]
        with self.assertRaisesRegex(Invalid, "duplicate protected input"):
            qualify(self.report, self.policy, policy_sha256=digest(self.policy))
        second["cluster"] = first["cluster"]
        result = qualify(self.report, self.policy, policy_sha256=digest(self.policy))
        self.assertEqual(result["quality"]["holdout"]["clusters"], 148)

    def test_suite_rejects_leakage_between_development_and_holdout(self):
        source = make_suite("text_normalization")
        seed = source["cases"][0]
        dev = {**seed, "id": "dev", "cluster": "dev", "split": "development"}
        second_dev = {**dev, "id": "other", "cluster": "other"}
        validate_suite({**source, "cases": [dev, second_dev]}, source["workflow"])
        holdout = {**second_dev, "split": "holdout"}
        for rows in ([dev, holdout], [holdout, dev]):
            with self.subTest(order=rows[0]["split"]), self.assertRaisesRegex(Invalid, "duplicate protected input"):
                validate_suite({**source, "cases": rows}, source["workflow"])

    def test_critical_rejection_and_oracle_outage_are_distinct(self):
        result = deepcopy(self.report)
        target = next(row for row in result["rows"] if row["critical"])
        mark(target["runs"]["candidate"], "INCONCLUSIVE")
        observed = qualify(result, self.policy, policy_sha256=digest(self.policy))
        self.assertEqual(observed["decision"], "INCONCLUSIVE")
        self.assertIn("complete oracle observation", observed["outstanding"])
        mark(target["runs"]["candidate"], "REJECTED")
        observed = qualify(result, self.policy, policy_sha256=digest(self.policy))
        self.assertEqual(observed["decision"], "REJECT")
        self.assertEqual(observed["critical_failures"], ["unsupported"])

    def test_drift_freezes_on_quality_and_cost_increase(self):
        current = deepcopy(self.report)
        for row in current["rows"][:10]:
            mark(row["runs"]["candidate"], "REJECTED")

        def cost(report, total):
            return {"report_sha256": digest(report), "economics": {
                "basis": "measured", "candidate": {"fully_loaded_nanos": total, "accepted": 100}}}

        pin = digest(self.policy)
        result = compare_windows(self.report, current, self.policy, self.policy,
                                 previous_sha256=pin, current_sha256=pin,
                                 previous_cost=cost(self.report, 100), current_cost=cost(current, 130))
        self.assertEqual(result["decision"], "FREEZE")
        self.assertEqual(len(result["triggers"]), 2)
        self.assertEqual(result["cost_change"], "3/10")
        self.assertEqual(result["cluster_mix_distance"], 0)
        current["host"]["platform"] = "other"
        with self.assertRaises(Invalid):
            compare_windows(self.report, current, self.policy, self.policy,
                            previous_sha256=pin, current_sha256=pin)

    def test_drift_without_cost_is_inconclusive(self):
        pin = digest(self.policy)
        result = compare_windows(self.report, self.report, self.policy, self.policy,
                                 previous_sha256=pin, current_sha256=pin)
        self.assertEqual(result["decision"], "INCONCLUSIVE")

    def test_sensitivity_requires_short_payback_and_positive_savings_under_stress(self):
        def attempt(compute, fallback=0):
            return {"status": "accepted", "costs": dict.fromkeys(CATEGORIES, 0)
                    | {"compute": compute, "fallback": fallback}}
        result = sensitivity([attempt(20)], [attempt(8, 1)], investment=1000, maintenance=10, volume=100)
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(result["scenarios"]["half_volume"]["monthly_savings_nanos"], "540")
        self.assertEqual(result["scenarios"]["double_candidate_fallback_cost"]["monthly_savings_nanos"], "990")
        self.assertEqual(result["scenarios"]["candidate_compute_plus_25_percent"]["monthly_savings_nanos"], "890")
        for name, positive, payback in (("observed", 1, 17), ("half_volume", 2, 33),
                                        ("double_candidate_fallback_cost", 2, 18),
                                        ("candidate_compute_plus_25_percent", 2, 20)):
            case = result["scenarios"][name]
            self.assertEqual(case["minimum_monthly_volume_for_positive_savings"], positive)
            self.assertEqual(case["minimum_monthly_volume_for_six_month_payback"], payback)
        adverse = sensitivity([attempt(20)], [attempt(10, 5)], investment=1, maintenance=0, volume=100)
        self.assertEqual(adverse["decision"], "FAIL")
        fallback = adverse["scenarios"]["double_candidate_fallback_cost"]
        self.assertIsNone(fallback["minimum_monthly_volume_for_positive_savings"])
        self.assertIsNone(fallback["minimum_monthly_volume_for_six_month_payback"])

        boundary = sensitivity([attempt(20)], [attempt(10)], investment=60, maintenance=10, volume=2)
        observed = boundary["scenarios"]["observed"]
        self.assertEqual(observed["payback_months"], "6")
        self.assertEqual(observed["minimum_monthly_volume_for_six_month_payback"], 2)
        self.assertEqual(boundary["scenarios"]["half_volume"]["monthly_savings_nanos"], "0")
        self.assertEqual(boundary["scenarios"]["half_volume"]["minimum_monthly_volume_for_positive_savings"], 3)

    def test_prepared_runner_matches_regular_execution(self):
        for name, keys in (("ticket_extraction", ("priority", "summary")), ("text_normalization", ())):
            source = workflow(name, keys)
            suite = make_suite(source.name)
            artifact = compile_workflow(source, capture(source, suite["cases"][0]["input"]))
            prepared = prepare_artifact(artifact)
            for row in suite["cases"]:
                self.assertEqual(prepared(row["input"]), run(artifact, row["input"]))
            artifact["manifest"]["candidate"]["nodes"].clear()
            self.assertEqual(prepared(suite["cases"][0]["input"]).status, "ok")

    def test_evaluator_outage_does_not_claim_regression(self):
        class Offline:
            identity = IDENTITY

            def evaluate(self, case, outcome):
                return OracleDecision("INCONCLUSIVE", "oracle_unavailable", {})

        source = workflow("text_normalization")
        suite = make_suite(source.name)
        artifact = compile_workflow(source, capture(source, suite["cases"][0]["input"]))
        result = evaluate(artifact, suite, repeats=1, oracle=Offline())
        self.assertEqual(result["decision"], "INCONCLUSIVE")
        self.assertIn("oracle observation incomplete", result["splits"]["holdout"]["reasons"])


if __name__ == "__main__":
    unittest.main()
