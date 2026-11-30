"""Ensure qualification compares the selected control rather than embedded fallback."""
from copy import deepcopy
import unittest

from distillanything.codec import Invalid, digest
from distillanything.compiler import compile_workflow
from distillanything.evaluate import evaluate
from distillanything.qualification import qualify
from distillanything.runtime import Outcome, capture
from examples.benchmark import make_suite, workflow
from distillanything.oracle import OracleDecision


class ReferenceTest(unittest.TestCase):
    def test_reference_lane_is_paired_and_policy_pinned(self):
        class Exact:
            identity = {"name": "verify-anything", "adapter_version": 1,
                        "engine_version": "test", "contract_sha256": "1" * 64}

            def evaluate(self, case, outcome):
                accepted = outcome.status == "ok" and outcome.value == case["expected"]
                return OracleDecision("ACCEPTED" if accepted else "REJECTED", "fixture", {})

        source = workflow("text_normalization")
        suite = make_suite(source.name)
        artifact = compile_workflow(source, capture(source, suite["cases"][0]["input"]))
        selected = "5" * 64
        report = evaluate(artifact, suite, repeats=1, oracle=Exact(),
                          reference=lambda value: Outcome("ok", "deliberate mismatch"),
                          reference_sha256=selected)
        holdout = report["splits"]["holdout"]
        self.assertEqual(holdout["baseline_rate"], 0)
        self.assertEqual(holdout["candidate_rate"], 1)
        self.assertEqual(report["variant_hashes"]["baseline"], selected)
        self.assertEqual(report["variant_hashes"]["original"], artifact["manifest"]["baseline_sha256"])
        self.assertTrue(report["rows"][0]["runs"]["original"]["accepted"])

        policy = {name: report[name] for name in ("version", "artifact_sha256", "suite_sha256",
                                                 "oracle_source_sha256", "oracle")}
        policy.update(profile="mvp", baseline_sha256=selected)
        qualify(report, policy, policy_sha256=digest(policy))
        wrong_pin = deepcopy(policy)
        wrong_pin["baseline_sha256"] = "7" * 64
        with self.assertRaises(Invalid):
            qualify(report, wrong_pin, policy_sha256=digest(wrong_pin))

        with self.assertRaises(Invalid):
            evaluate(artifact, suite, reference=lambda value: None)
        ordinary = evaluate(artifact, suite, repeats=1)
        self.assertNotIn("original", ordinary["variant_hashes"])
        self.assertEqual(ordinary["variant_hashes"]["baseline"], artifact["manifest"]["baseline_sha256"])
