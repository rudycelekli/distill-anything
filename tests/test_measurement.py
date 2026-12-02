"""Validate attributable measurements and exact cost allocations."""
import unittest
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from distillanything.codec import Invalid, digest, load, write_new
from distillanything.economics import CATEGORIES
from distillanything.evaluate import METHOD
from distillanything.measurement import build_ledger, cost_template
from distillanything.qualification import qualify

PIN = "e" * 64
ZERO = {"kind": "zero", "evidence_sha256": PIN}


def rate(quantity, *, basis="contracted", numerator=1, denominator=1):
    return {"kind": "rate", "unit": "nanosecond", "quantity": quantity,
            "nanodollars_per_unit": {"numerator": numerator, "denominator": denominator},
            "rate_basis": basis, "usage_sha256": PIN, "rate_sha256": PIN}


def receipt(case_id, arm, index, verdict):
    return {"verdict": verdict, "code": "fixture", "evidence_sha256": digest([case_id, arm, index])}


def row(case_id, supported=True):
    arms = {}
    for arm in ("baseline", "candidate"):
        verdicts = ("ACCEPTED", "REJECTED") if arm == "baseline" and case_id == "b" else (
            "ACCEPTED", "ACCEPTED")
        arms[arm] = {"accepted": all(verdict == "ACCEPTED" for verdict in verdicts),
                     "samples_ns": [100, 100],
                     "oracle_receipts": [receipt(case_id, arm, i, verdict)
                                         for i, verdict in enumerate(verdicts)]}
    return {"id": case_id, "cluster": case_id, "split": "holdout", "critical": False,
            "supported": supported, "input_sha256": digest(case_id), "runs": arms}


class MeasurementTest(unittest.TestCase):
    def setUp(self):
        self.policy = {"version": 1, "profile": "mvp", "artifact_sha256": PIN,
                       "suite_sha256": PIN, "oracle_source_sha256": PIN,
                       "oracle": {"name": "verify-anything", "adapter_version": 1,
                                  "engine_version": "test", "contract_sha256": PIN}}
        self.report = {"version": 1, "method": METHOD, "repeats": 2,
                       **{k: v for k, v in self.policy.items() if k not in {"version", "profile"}},
                       "rollback_sha256": PIN, "rows": [row("a"), row("b"), row("c", False)]}
        self.observations = {"version": 1, "report_sha256": digest(self.report), "allocations": [],
                             "attempts": {case["id"]: {
                                 arm: [{"oracle_evidence_sha256": ev["evidence_sha256"],
                                        "costs": deepcopy(dict.fromkeys(CATEGORIES, ZERO))}
                                       for ev in run["oracle_receipts"]]
                                 for arm, run in case["runs"].items()}
                                 for case in self.report["rows"]}}
        self.addCleanup(self.observations.clear)

    def build(self):
        return build_ledger(self.report, self.observations, report_sha256=digest(self.report),
                            observations_sha256=digest(self.observations))

    def attempt(self, category, value, case="a", arm="baseline", index=0):
        self.observations["attempts"][case][arm][index]["costs"][category] = value

    def allocate(self, category, weights, amount, arm="baseline"):
        self.observations["allocations"].append({"variant": arm, "category": category,
                                                 "weights": weights, "observation": amount,
                                                 "allocation_sha256": PIN})

    def test_cli_template_binds_every_holdout_repeat_without_inventing_costs(self):
        self.report["rows"].append({**row("development"), "split": "development"})
        pin = digest(self.report)
        with TemporaryDirectory() as tmp:
            report, template = (Path(tmp) / name for name in ("report.json", "observations.json"))
            write_new(report, self.report)
            command = [sys.executable, "-m", "distillanything", "cost-template", str(report), "-o", str(template),
                       "--report-sha256"]
            denied = subprocess.run(command + [PIN], capture_output=True)
            self.assertEqual(denied.returncode, 2)
            self.assertFalse(template.exists())
            subprocess.run(command + [pin], check=True, capture_output=True)
            observations = load(template)
        self.assertEqual(set(observations["attempts"]), {"a", "b", "c"})
        for case, pair in self.observations["attempts"].items():
            for arm, attempts in pair.items():
                self.assertEqual(observations["attempts"][case][arm], [
                    {"oracle_evidence_sha256": attempt["oracle_evidence_sha256"],
                     "costs": dict.fromkeys(CATEGORIES)} for attempt in attempts
                ])
        result = build_ledger(self.report, observations, report_sha256=pin, observations_sha256=digest(observations))
        self.assertEqual(result["source_counts"], {"unknown": 120})
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["ledger"])

    def test_template_prices_every_repeat_and_preserves_other_cost_gaps(self):
        for case in self.report["rows"]:
            for run in case["runs"].values():
                run["verification_samples_ns"] = [10, 20]
        rate = {"nanodollars_per_unit": {"numerator": 3, "denominator": 2},
                "rate_basis": "reference", "rate_sha256": PIN}
        rates = {"version": 1, "baseline": {"compute": rate, "verification": None},
                 "candidate": {"compute": None, "verification": rate}}
        report_pin = digest(self.report)
        rates_pin = digest(rates)
        with TemporaryDirectory() as tmp:
            report, rate_file, destination = (Path(tmp) / name for name in ("report.json", "rates.json", "costs.json"))
            write_new(report, self.report)
            write_new(rate_file, rates)
            command = [sys.executable, "-m", "distillanything", "cost-template", str(report),
                       "--report-sha256", report_pin, "--timing-rates", str(rate_file),
                       "--timing-rates-sha256", rates_pin, "-o", str(destination)]
            subprocess.run(command, check=True, capture_output=True)
            observations = load(destination)
        for case_id, attempts in observations["attempts"].items():
            first, second = attempts["candidate"]
            self.assertEqual([a["costs"]["verification"]["quantity"] for a in (first, second)], [10, 20])
            self.assertIsNone(first["costs"]["compute"])
            self.assertEqual(first["costs"]["verification"]["usage_sha256"], digest({
                "report_sha256": report_pin, "case": case_id, "variant": "candidate",
                "repeat": 1, "series": "verification_samples_ns", "quantity_ns": 10,
            }))
        result = build_ledger(self.report, observations, report_sha256=report_pin,
                              observations_sha256=digest(observations))
        self.assertEqual(result["accepted"], {"baseline": 1, "candidate": 2})
        self.assertEqual(result["source_counts"], {"illustrative": 12, "unknown": 108})
        self.assertEqual(result["known_subtotal_nanos"]["baseline"]["compute"], 900)
        self.assertEqual(result["known_subtotal_nanos"]["candidate"]["verification"], 135)
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["ledger"])

    def test_timing_rates_require_matching_pin_and_complete_requested_samples(self):
        report_pin = digest(self.report)
        rate = {"nanodollars_per_unit": {"numerator": 1, "denominator": 1},
                "rate_basis": "contracted", "rate_sha256": PIN}
        rates = {"version": 1, "baseline": {"compute": None, "verification": None},
                 "candidate": {"compute": None, "verification": rate}}
        with self.assertRaisesRegex(Invalid, "supplied commitment"):
            cost_template(self.report, report_sha256=report_pin, timing_rates=rates, timing_rates_sha256=PIN)
        with self.assertRaisesRegex(Invalid, "complete timing samples"):
            cost_template(self.report, report_sha256=report_pin, timing_rates=rates, timing_rates_sha256=digest(rates))

    def test_cli_applies_evidenced_zeros_only_to_the_declared_arm_and_category(self):
        report_pin = digest(self.report)
        declarations = {"version": 1, "report_sha256": report_pin, "baseline": {"tools": PIN}, "candidate": {}}
        with TemporaryDirectory() as tmp:
            report, zeros, output = (Path(tmp) / name for name in ("report.json", "zeros.json", "costs.json"))
            write_new(report, self.report)
            write_new(zeros, declarations)
            command = [sys.executable, "-m", "distillanything", "cost-template", str(report),
                       "--report-sha256", report_pin, "--zero-costs", str(zeros), "-o", str(output)]
            for flags in ([], ["--zero-costs-sha256", PIN]):
                self.assertEqual(subprocess.run(command + flags, capture_output=True).returncode, 2)
                self.assertFalse(output.exists())
            subprocess.run(command + ["--zero-costs-sha256", digest(declarations)], check=True, capture_output=True)
            observations = load(output)
        for pair in observations["attempts"].values():
            self.assertTrue(all(attempt["costs"]["tools"] == ZERO for attempt in pair["baseline"]))
            self.assertTrue(all(attempt["costs"]["tools"] is None for attempt in pair["candidate"]))
        result = build_ledger(self.report, observations, report_sha256=report_pin,
                              observations_sha256=digest(observations))
        self.assertEqual(result["source_counts"], {"measured": 6, "unknown": 114})
        self.assertIsNone(result["ledger"])

    def test_zero_costs_reject_wrong_report_and_overlap_with_timing(self):
        report_pin = digest(self.report)
        declarations = {"version": 1, "report_sha256": PIN, "baseline": {"compute": PIN}, "candidate": {}}
        with self.assertRaisesRegex(Invalid, "different paired report"):
            cost_template(self.report, report_sha256=report_pin, zero_costs=declarations,
                          zero_costs_sha256=digest(declarations))
        declarations["report_sha256"] = report_pin
        rate = {"nanodollars_per_unit": {"numerator": 1, "denominator": 1},
                "rate_basis": "contracted", "rate_sha256": PIN}
        rates = {"version": 1, "baseline": {"compute": rate, "verification": None},
                 "candidate": {"compute": None, "verification": None}}
        with self.assertRaisesRegex(Invalid, "cannot be timed and declared zero"):
            cost_template(self.report, report_sha256=report_pin, timing_rates=rates, timing_rates_sha256=digest(rates),
                          zero_costs=declarations, zero_costs_sha256=digest(declarations))

    def test_hook_into_qualification_excludes_refusals_and_charges_all_costs(self):
        self.attempt("compute", rate(7))
        self.attempt("compute", rate(5), case="b", index=1)
        self.attempt("compute", rate(10), case="c")
        self.attempt("compute", rate(3), arm="candidate")
        result = self.build()
        self.assertEqual(result["status"], "measured")
        self.assertEqual(result["accepted"], {"baseline": 1, "candidate": 2})
        evidence = qualify(self.report, self.policy, policy_sha256=digest(self.policy),
                           ledger=result["ledger"])
        self.assertEqual(evidence["economics"]["baseline"]["fully_loaded_nanos"], 22)
        self.assertEqual(evidence["economics"]["candidate"]["fully_loaded_nanos"], 3)
        self.assertEqual(evidence["economics"]["ratio"], "44/3")

    def test_illustrative_rate_does_not_count_as_measured_money(self):
        self.attempt("compute", rate(10, basis="reference"))
        result = self.build()
        self.assertEqual(result["status"], "illustrative")
        self.assertEqual(result["ledger"]["basis"], "illustrative")

    def test_explicit_unknown_keeps_known_subtotal_and_blocks_ledger(self):
        self.attempt("compute", rate(10))
        self.attempt("compute", None, index=1)
        self.allocate("allocated_maintenance", {"b": 1, "c": 1}, None)
        result = self.build()
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["ledger"])
        self.assertEqual(result["known_subtotal_nanos"]["baseline"]["compute"], 10)
        self.assertEqual([(line["case"], line["category"]) for line in result["missing"]],
                         [("a", "compute"), ("b", "allocated_maintenance"),
                          ("c", "allocated_maintenance")])

    def test_cli_coverage_distinguishes_attempts_shares_and_distinct_cases(self):
        self.attempt("compute", None)
        self.attempt("compute", rate(10, basis="reference"), index=1)
        self.allocate("compute", {"a": 1, "b": 1}, None)
        self.allocate("compute", {"a": 1}, ZERO)
        self.attempt("tools", None, arm="candidate")
        with TemporaryDirectory() as tmp:
            report, observations = (Path(tmp) / name for name in ("report.json", "costs.json"))
            write_new(report, self.report)
            write_new(observations, self.observations)
            cmd = [sys.executable, "-m", "distillanything", "measure-costs", str(report), str(observations),
                   "--report-sha256", digest(self.report), "--observations-sha256", digest(self.observations),
                   "--coverage-only"]
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 3)
            self.assertEqual(subprocess.run(cmd + ["--ledger-only"], capture_output=True).returncode, 2)
        coverage = json.loads(run.stdout)
        self.assertEqual(set(coverage), {"version", "scope", "status", "holdout_cases", "repeats", "coverage"})
        self.assertEqual(coverage["status"], "incomplete")
        self.assertEqual(coverage["coverage"]["baseline"]["compute"], {
            "attempts": {"measured": 4, "illustrative": 1, "unknown": 1},
            "allocation_shares": {"unknown": 2, "measured": 1}, "cases_with_unknown": 2,
        })
        self.assertEqual(coverage["coverage"]["candidate"]["tools"], {
            "attempts": {"measured": 5, "unknown": 1}, "allocation_shares": {}, "cases_with_unknown": 1,
        })

    def test_weighted_shared_allocation_and_exact_rate_rounding(self):
        self.allocate("allocated_development", {"a": 1, "b": 1, "c": 2},
                      {"kind": "billed", "nanodollars": 7, "evidence_sha256": PIN})
        for case in self.observations["attempts"]:
            self.attempt("compute", rate(1, numerator=1, denominator=3), case=case)
        result = self.build()
        ledger = result["ledger"]["cases"]
        self.assertEqual([ledger[k]["baseline"]["costs"]["allocated_development"] for k in "abc"],
                         [2, 2, 3])
        self.assertEqual([ledger[k]["baseline"]["costs"]["compute"] for k in "abc"], [1, 0, 0])

    def test_pins_and_per_repeat_receipt_are_required(self):
        with self.assertRaises(Invalid):
            build_ledger(self.report, self.observations, report_sha256="0" * 64,
                         observations_sha256=digest(self.observations))
        attempts = self.observations["attempts"]["a"]["baseline"]
        attempts[0], attempts[1] = attempts[1], attempts[0]
        with self.assertRaisesRegex(Invalid, "not bound"):
            self.build()
        attempts.pop()
        with self.assertRaisesRegex(Invalid, "every observed repeat"):
            self.build()

    def test_missing_attempt_unknown_amount_and_explicit_zero_differ(self):
        del self.observations["attempts"]["a"]["candidate"][0]["costs"]["tools"]
        with self.assertRaises(Invalid):
            self.build()
        self.attempt("tools", None, arm="candidate")
        self.assertIsNone(self.build()["ledger"])
        self.attempt("tools", ZERO, arm="candidate")
        self.assertEqual(self.build()["status"], "measured")

    def test_rejects_invalid_rate_and_out_of_scope_allocations(self):
        self.attempt("compute", rate(4, denominator=0))
        with self.assertRaisesRegex(Invalid, "denominator"):
            self.build()
        self.attempt("compute", rate(4))
        self.allocate("human_oversight", {"case_not_in_report": 1}, ZERO)
        with self.assertRaisesRegex(Invalid, "outside"):
            self.build()
