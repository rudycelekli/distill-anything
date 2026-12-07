"""Protected custody checks using isolated, synthetic reviewer data."""
import unittest
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from distillanything.codec import Invalid, digest, encode, load, write_new
from distillanything.compiler import compile_workflow
from distillanything.custody import (
    audit_json_groups, evaluate_protected, export_receipt, freeze, qualify_protected, review_record, select_reference,
)
from distillanything.economics import CATEGORIES
from distillanything.ir import parse
from distillanything.oracle import OracleDecision
from distillanything.reference import validate_outcome
from distillanything.runtime import Outcome
from examples.benchmark import node, workflow


class SyntheticOracle:
    identity = {"name": "verify-anything", "adapter_version": 1,
                "engine_version": "0.1.0a1", "contract_sha256": "d" * 64}

    def evaluate(self, case, outcome):
        status = "ok" if case["supported"] else "inconclusive"
        accepted = outcome.status == status and outcome.value == case["expected"]
        return OracleDecision("ACCEPTED" if accepted else "REJECTED", "fixture", {})


def _case(index, split="holdout"):
    return {"id": f"private-ID-{index}", "cluster": f"private-CLUSTER-{index}", "split": split,
            "supported": True, "critical": False, "input": f" private-LABEL-{index} ",
            "expected": f"private-LABEL-{index}"}


class CustodyTest(unittest.TestCase):
    def setUp(self):
        spec = workflow("protected_example").document()
        spec["nodes"] = [node("strip", "string_steps", ["input"], ["strip"], observed=False)]
        spec["output"] = "strip"
        self.artifact = compile_workflow(parse(spec))
        self.suite = {"version": 1, "workflow": "protected_example",
                      "cases": [_case(i) for i in range(12)] + [_case(12, "shift")]}
        self.oracle = SyntheticOracle()
        self.lock = self._freeze()

    def _freeze(self, *, repeats=1, **options):
        return freeze(self.artifact, self.suite, artifact_sha256=self.artifact["sha256"],
                      profile="mvp", repeats=repeats, oracle=self.oracle, **options)

    def _evaluate(self, lock=None, **options):
        lock = self.lock if lock is None else lock
        return evaluate_protected(self.artifact, self.suite, lock, lock_sha256=digest(lock),
                                  oracle=self.oracle, **options)

    def test_reference_selection_chooses_fastest_eligible_control(self):
        suite = {**self.suite, "cases": [_case(1, "development"),
                                        dict(_case(2, "regression"), supported=False, expected=None)]}
        clock = 0

        def implementation(cost, refuses):
            def run(value):
                nonlocal clock
                clock += cost
                return Outcome("inconclusive") if refuses and "-2 " in value else Outcome("ok", value.strip())
            return run

        refs = {"a" * 64: implementation(10, True), "b" * 64: implementation(5, True),
                "c" * 64: implementation(1, False)}
        with patch("distillanything.custody.perf_counter_ns", side_effect=lambda: clock):
            result = select_reference(suite, refs, suite_sha256=digest(suite), repeats=3)
        self.assertEqual(result["selected_reference_sha256"], "b" * 64)
        self.assertEqual(result["references"]["b" * 64]["supported_p95_ns"], 5)
        self.assertFalse(result["references"]["c" * 64]["eligible"])
        self.assertEqual(result["references"]["c" * 64]["matched_refusals"], 0)
        with self.assertRaisesRegex(Invalid, "only development and regression"):
            select_reference(self.suite, refs, suite_sha256=digest(self.suite), repeats=3)

    def test_freeze_uses_the_pinned_selection_for_the_exact_development_suite(self):
        dev = {**self.suite, "cases": [_case(90, "development")]}

        def correct(value):
            return Outcome("ok", value.strip())

        refs = {"a" * 64: correct, "b" * 64: lambda value: Outcome("ok", value)}
        selection = select_reference(dev, refs, suite_sha256=digest(dev), repeats=1)
        pin = digest(selection)
        options = {"reference_selection": selection, "reference_selection_sha256": pin, "json_development_suite": dev}
        lock = self._freeze(**options)
        self.assertEqual(lock["policy"]["baseline_sha256"], "a" * 64)
        self.assertEqual(lock["reference_selection_sha256"], pin)
        with self.assertRaisesRegex(Invalid, "approved reviewer reference"):
            self._evaluate(lock, json_development_suite=dev, reference=correct, reference_sha256="b" * 64)
        report = self._evaluate(lock, json_development_suite=dev, reference=correct, reference_sha256="a" * 64)
        receipt = export_receipt(lock, report, lock_sha256=digest(lock), report_sha256=digest(report))
        self.assertNotIn(pin.encode(), encode(receipt))
        with self.assertRaisesRegex(Invalid, "does not match the development suite"):
            self._freeze(**{**options, "json_development_suite": {**dev, "cases": [_case(91, "development")]}})
        forged = {**selection, "selected_reference_sha256": "b" * 64}
        with self.assertRaises(Invalid):
            self._freeze(**{**options, "reference_selection": forged})
        with self.assertRaisesRegex(Invalid, "lowest-p95 eligible winner"):
            self._freeze(**{**options, "reference_selection": forged, "reference_selection_sha256": digest(forged)})

    def test_exports_aggregate_without_raw_data_or_dictionary_targets(self):
        report = self._evaluate()
        receipt = export_receipt(self.lock, report, lock_sha256=digest(self.lock),
                                 report_sha256=digest(report))
        self.assertEqual(receipt["version"], 2)
        self.assertEqual(receipt["minimum_public_clusters"], 10)
        self.assertEqual(receipt["cohorts"]["holdout"]["supported"]["cases"], 12)
        self.assertEqual(receipt["cohorts"]["holdout"]["supported"]["accepted"]["candidate"], 12)
        self.assertNotIn("p95_case_latency_ns", receipt["cohorts"]["holdout"]["supported"])
        self.assertEqual(receipt["cohorts"]["shift"]["supported"], {"suppressed": True})
        self.assertEqual(receipt["baseline_kind"], "embedded_original")
        self.assertNotIn(digest(report).encode(), encode(receipt))
        self.assertNotIn(digest(self.suite).encode(), encode(receipt))
        self.assertNotIn(self.lock["public_commitment_nonce"].encode(), encode(receipt))
        self.assertNotIn(b"private-", encode(receipt))
        self.assertNotIn("evaluation_disposition", receipt)

    def test_opt_in_p95_uses_per_case_medians_and_requires_twenty_clusters(self):
        self.suite["cases"].extend(_case(i) for i in range(13, 21))
        lock = self._freeze(repeats=3)
        report = self._evaluate(lock)
        supported = [row for row in report["rows"] if row["split"] == "holdout"]
        for index, row in enumerate(supported, 1):
            row["runs"]["baseline"]["samples_ns"] = [1, 1_000, index * 10]
            row["runs"]["candidate"]["samples_ns"] = [1_000, index * 5, 1]
        options = {"lock_sha256": digest(lock), "include_p95": True}
        receipt = export_receipt(lock, report, report_sha256=digest(report), **options)
        self.assertEqual(receipt["version"], 3)
        self.assertEqual(receipt["minimum_p95_clusters"], 20)
        self.assertEqual(receipt["cohorts"]["holdout"]["supported"]["p95_case_latency_ns"],
                         {"baseline": 190, "candidate": 95})
        self.assertEqual(receipt["cohorts"]["shift"]["supported"], {"suppressed": True})

        supported[-1]["cluster"] = supported[0]["cluster"]
        receipt = export_receipt(lock, report, report_sha256=digest(report), **options)
        cohort = receipt["cohorts"]["holdout"]["supported"]
        self.assertEqual(cohort["cases"], 20)
        self.assertEqual(cohort["p95_case_latency_ns"], {"suppressed": True})

    def test_public_export_suppresses_large_cohorts_with_few_clusters(self):
        for row in self.suite["cases"]:
            if row["split"] == "holdout":
                row["cluster"] = "private-shared-cluster"
        lock = self._freeze()
        report = self._evaluate(lock)
        receipt = export_receipt(lock, report, lock_sha256=digest(lock), report_sha256=digest(report))
        self.assertEqual(sum(row["split"] == "holdout" for row in report["rows"]), 12)
        self.assertEqual(receipt["cohorts"]["holdout"]["supported"], {"suppressed": True})
        self.assertNotIn("evaluation_disposition", receipt)

    def test_private_labels_and_installed_source_cannot_move_after_freeze(self):
        suite = deepcopy(self.suite)
        suite["cases"][0]["expected"] += "changed"
        with self.assertRaises(Invalid):
            evaluate_protected(self.artifact, suite, self.lock, lock_sha256=digest(self.lock),
                               oracle=self.oracle)
        with patch("distillanything.custody._installed_source", return_value="a" * 64):
            with self.assertRaises(Invalid):
                self._evaluate()
        with patch("distillanything.custody._runtime_identity", return_value=dict(self.lock["runtime"], unicode="0")):
            with self.assertRaisesRegex(Invalid, "runtime"):
                self._evaluate()

    def test_freeze_rejects_development_rows_and_substituted_artifact(self):
        self.suite["cases"].append(_case(1000, "development"))
        with self.assertRaises(Invalid):
            self._freeze()
        with self.assertRaises(Invalid):
            freeze(self.artifact, self.suite, artifact_sha256="a" * 64, profile="mvp", repeats=1,
                   oracle=self.oracle)

    def test_freeze_keeps_exact_duplicate_inputs_in_one_protected_cluster(self):
        original, duplicate = self.suite["cases"][:2]
        duplicate["input"], duplicate["expected"] = original["input"], original["expected"]
        with self.assertRaisesRegex(Invalid, "duplicate protected input") as error:
            self._freeze()
        self.assertNotIn("private", str(error.exception))
        duplicate["cluster"] = original["cluster"]
        lock = self._freeze()
        self.assertEqual(len(self._evaluate(lock)["rows"]), 13)
        duplicate.update(split="shift", cluster="another-cluster")
        with self.assertRaisesRegex(Invalid, "duplicate protected input"):
            self._freeze()

    def test_json_group_audit_detects_reformatting_without_exposing_values(self):
        development = {"version": 1, "workflow": self.suite["workflow"], "cases": [
            dict(_case(101, "development"), input='{"private-value":"x","flag":1}'),
            dict(_case(102, "regression"), input="private malformed input"),
        ]}
        protected = {**self.suite, "cases": [
            dict(_case(201), input=' {"flag":1,"private-value":"\\u0078"} '),
            dict(_case(202), input='{"flag":true,"private-value":"x"}'),
            dict(_case(203, "shift"), input='{"flag":true, "private-value":"x"}'),
            dict(_case(204, "safety"), input="private malformed input"),
        ]}
        audit = audit_json_groups(development, protected)
        self.assertEqual(audit["status"], "overlap")
        self.assertEqual(audit["counts"]["protected"], {"json_objects": 3, "exact_text": 1})
        self.assertEqual([(row["first"]["suite"], row["first"]["row"], row["later"]["row"], row["comparison"])
                          for row in audit["conflicts"]], [
            ("development", 1, 1, "json_objects"), ("protected", 2, 3, "json_objects"),
            ("development", 2, 4, "exact_text"),
        ])
        self.assertNotIn(b"private", encode(audit))
        with TemporaryDirectory() as tmp:
            dev, held, output = (Path(tmp) / name for name in ("dev.json", "held.json", "audit.json"))
            write_new(dev, development)
            write_new(held, protected)
            command = [sys.executable, "-m", "distillanything.custody", "audit-json-groups", str(dev), str(held),
                       "-o", str(output)]
            run = subprocess.run(command, capture_output=True)
            self.assertEqual(run.returncode, 4)
            self.assertEqual(json.loads(run.stdout)["audit_sha256"], digest(audit))
            self.assertEqual(load(output), audit)
        protected["cases"] = [protected["cases"][1]]
        self.assertEqual(audit_json_groups(development, protected)["status"], "clear")

    def test_public_export_requires_separately_pinned_report(self):
        report = self._evaluate()
        trusted_report_sha = digest(report)
        report["variant_hashes"]["baseline"] = "c" * 64
        for pin in (trusted_report_sha, digest(report)):
            with self.assertRaises(Invalid):
                export_receipt(self.lock, report, lock_sha256=digest(self.lock), report_sha256=pin)

    def test_frozen_json_audit_rejects_overlap_and_requires_same_development_suite(self):
        self.suite["cases"][0]["input"] = '{"private":1,"other":2}'
        dev = {"version": 1, "workflow": self.suite["workflow"], "cases": [
            dict(_case(50, "development"), input='{ "other":2, "private":1 }'),
        ]}
        with self.assertRaisesRegex(Invalid, "JSON input groups overlap"):
            self._freeze(json_development_suite=dev)
        dev["cases"][0]["input"] = '{ "private":3 }'
        lock = self._freeze(json_development_suite=dev)
        self.assertEqual(lock["json_group_audit"], {"development_sha256": digest(dev),
                                                  "audit_sha256": digest(audit_json_groups(dev, self.suite))})
        with self.assertRaisesRegex(Invalid, "both freeze and evaluation"):
            self._evaluate(lock)
        with self.assertRaisesRegex(Invalid, "both freeze and evaluation"):
            self._evaluate(self._freeze(), json_development_suite=dev)
        changed = deepcopy(dev)
        changed["cases"][0]["input"] += " "
        with self.assertRaisesRegex(Invalid, "does not match the reviewer lock"):
            self._evaluate(lock, json_development_suite=changed)
        report = self._evaluate(lock, json_development_suite=dev)
        receipt = export_receipt(lock, report, lock_sha256=digest(lock), report_sha256=digest(report))
        for private_pin in lock["json_group_audit"].values():
            self.assertNotIn(private_pin.encode(), encode(receipt))

    def test_group_pointer_finds_distinct_events_for_the_same_entity(self):
        dev = {"version": 1, "workflow": self.suite["workflow"], "cases": [
            dict(_case(90, "development"), input='{"repo":{"id":"private-id"},"event":1}'),
        ]}
        retained = dict(_case(91), input='{"repo":{"id":"private-id"},"event":2}')
        refused = dict(_case(92, "safety"), input="bad payload", supported=False, expected=None)
        self.suite["cases"] = [retained, refused]
        self.assertEqual(audit_json_groups(dev, self.suite)["status"], "clear")
        result = audit_json_groups(dev, self.suite, group_pointer="/repo/id")
        self.assertEqual(result["status"], "overlap")
        self.assertEqual(result["conflicts"], [{"first": {"suite": "development", "row": 1},
                                               "later": {"suite": "protected", "row": 1},
                                               "comparison": "group_identity"}])
        self.assertEqual(result["counts"]["protected"]["unknown_group_identities"], 1)
        self.assertNotIn(b"private-id", encode(result))
        with self.assertRaisesRegex(Invalid, "groups overlap"):
            self._freeze(json_development_suite=dev, json_group_pointer="/repo/id")
        retained["input"] = '{"repo":{"id":true},"event":2}'
        with self.assertRaisesRegex(Invalid, "invalid JSON group identity at protected row 1"):
            audit_json_groups(dev, self.suite, group_pointer="/repo/id")
        retained["input"] = '{"repo":{"id":0},"event":2}'
        next_event = dict(_case(93), cluster=retained["cluster"], input='{"repo":{"id":0},"event":3}')
        self.suite["cases"].append(next_event)
        self.assertEqual(audit_json_groups(dev, self.suite, group_pointer="/repo/id")["status"], "clear")
        next_event["cluster"] = "separate-cluster"
        self.assertEqual(audit_json_groups(dev, self.suite, group_pointer="/repo/id")["status"], "overlap")
        self.suite["cases"].pop()
        lock = self._freeze(json_development_suite=dev, json_group_pointer="/repo/id")
        self.assertEqual(lock["json_group_audit"]["group_pointer"], "/repo/id")
        self.assertEqual(len(self._evaluate(lock, json_development_suite=dev)["rows"]), 2)
        with self.assertRaisesRegex(Invalid, "requires a development suite"):
            self._freeze(json_group_pointer="/repo/id")

    def test_external_direct_reference_requires_frozen_commitment(self):
        calls = []

        def reference(value):
            calls.append(value)
            return Outcome("ok", value.strip())

        lock = self._freeze(reference_sha256="c" * 64)
        with self.assertRaises(Invalid):
            self._evaluate(lock, reference=reference, reference_sha256="b" * 64)
        with self.assertRaises(Invalid):
            self._evaluate(lock)
        with self.assertRaises(Invalid):
            self._evaluate(reference=reference, reference_sha256="c" * 64)
        report = self._evaluate(lock, reference=reference, reference_sha256="c" * 64)
        self.assertEqual(report["variant_hashes"]["baseline"], "c" * 64)
        self.assertEqual(calls, [case["input"] for case in self.suite["cases"]])
        self.assertEqual(report["variant_hashes"]["original"], self.artifact["manifest"]["baseline_sha256"])

    def test_outcome_validation_is_charged_to_verification_for_each_arm(self):
        clock = 0

        def reference(text):
            nonlocal clock
            clock += 10
            return Outcome("ok", text.strip())

        def validate(outcome):
            nonlocal clock
            clock += 40
            validate_outcome(outcome)

        lock = self._freeze(reference_sha256="c" * 64)
        with (patch("distillanything.evaluate.perf_counter_ns", side_effect=lambda: clock),
              patch("distillanything.evaluate.validate_outcome", side_effect=validate)):
            report = self._evaluate(lock, reference=reference, reference_sha256="c" * 64)
        for row in report["rows"]:
            self.assertEqual(row["runs"]["baseline"]["samples_ns"], [10])
            for arm in row["runs"].values():
                self.assertEqual(arm["verification_samples_ns"], [40])

        bad_reference = lambda text: {"status": "ok", "value": text.strip()}
        with self.assertRaisesRegex(Invalid, "valid.*Outcome"):
            self._evaluate(lock, reference=bad_reference, reference_sha256="c" * 64)

    def test_reviewer_decision_binds_ledger(self):
        report = self._evaluate()
        entry = {"evidence_sha256": "a" * 64, "costs": dict.fromkeys(CATEGORIES, 1)}
        ledger = {"version": 1, "basis": "illustrative", "report_sha256": digest(report),
                  "cases": {row["id"]: {"baseline": entry, "candidate": entry}
                            for row in report["rows"] if row["split"] == "holdout"}}
        with self.assertRaises(Invalid):
            review_record(self.lock, report, dict(ledger, cases={}), reviewer="fixture",
                          decision="REJECT", lock_sha256=digest(self.lock), report_sha256=digest(report))
        result = review_record(self.lock, report, ledger, reviewer="Fixture Reviewer",
                               decision="REJECT", lock_sha256=digest(self.lock), report_sha256=digest(report))
        self.assertEqual(result["reviewer"], "Fixture Reviewer")
        self.assertEqual(result["policy_sha256"], digest(self.lock["policy"]))
        self.assertEqual(result["ledger_sha256"], digest(ledger))

        disposition = qualify_protected(self.lock, report, ledger, result, lock_sha256=digest(self.lock),
                                        report_sha256=digest(report), review_sha256=digest(result))
        self.assertEqual(disposition["decision"], "REJECT")
        self.assertIn("independent review rejected the decision packet", disposition["failed"])
        with self.assertRaises(Invalid):
            qualify_protected(self.lock, report, ledger, dict(result, decision="APPROVE"),
                              lock_sha256=digest(self.lock), report_sha256=digest(report),
                              review_sha256=digest(result))
