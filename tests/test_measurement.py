"""Validate attributable measurements and exact cost allocations."""
import unittest
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from distillanything.codec import Invalid, digest, load, write_new
from distillanything.economics import CATEGORIES
from distillanything.evaluate import METHOD
from distillanything.measurement import build_ledger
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
