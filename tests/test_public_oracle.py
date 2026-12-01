"""The dependency-free reviewer path uses exact typed, pinned evidence."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from distillanything.codec import Invalid, digest, load
from distillanything.oracle import make_oracle
from distillanything.qualification import qualify
from distillanything.runtime import Outcome
from examples.reviewer import rehearse


class PublicOracleTest(unittest.TestCase):
    def test_exact_json_preserves_types_and_requires_explicit_refusal(self):
        oracle = make_oracle("exact-json")
        case = {"supported": True, "expected": {"count": 1, "name": "é"}}
        matching = oracle.evaluate(case, Outcome("ok", {"name": "é", "count": 1}))
        self.assertTrue(matching.accepted)
        self.assertEqual(matching.evidence["expected_sha256"], matching.evidence["observed_sha256"])
        different = oracle.evaluate(case, Outcome("ok", {"name": "é", "count": True}))
        self.assertEqual(different.verdict, "REJECTED")
        self.assertEqual(oracle.evaluate({"supported": True, "expected": {"1": "value"}},
                                         Outcome("ok", {1: "value"})).code, "invalid_outcome_value")
        self.assertEqual(oracle.evaluate({"supported": True, "expected": [1]},
                                         Outcome("ok", (1,))).code, "invalid_outcome_value")
        unsupported = {"supported": False, "expected": None}
        self.assertTrue(oracle.evaluate(unsupported, Outcome("inconclusive")).accepted)
        self.assertEqual(oracle.evaluate(unsupported, Outcome("ok")).verdict, "REJECTED")

    def test_invalid_expected_and_observed_have_distinct_verdicts(self):
        oracle = make_oracle("exact-json")
        expected = {"supported": True, "expected": "result"}
        self.assertEqual(oracle.evaluate(dict(expected, expected=object()), Outcome("ok", "result")).verdict,
                         "INCONCLUSIVE")
        self.assertEqual(oracle.evaluate(expected, Outcome("ok", object())).verdict, "REJECTED")

    def test_public_rehearsal_uses_no_private_engine_and_validates_contract_pin(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "run"
            with patch("distillanything.oracle.VerifyAnythingOracle",
                       side_effect=AssertionError("private dependency requested")):
                decision, costs = rehearse(directory)
            self.assertNotEqual(decision["decision"], "ACCEPT")
            self.assertIsNone(costs["ledger"])
            self.assertEqual(costs["source_counts"], {"measured": 120, "illustrative": 120, "unknown": 360})
            report = load(directory / "report.json")
            lock = load(directory / "lock.json")
            self.assertEqual(report["oracle"]["name"], "exact-json")
            self.assertEqual(report["variant_hashes"]["baseline"], lock["policy"]["baseline_sha256"])
            self.assertTrue(report["rows"][0]["runs"]["baseline"]["oracle_receipts"])
            policy = deepcopy(lock["policy"])
            policy["oracle"]["contract_sha256"] = "a" * 64
            with self.assertRaisesRegex(Invalid, "contract"):
                qualify(report, policy, policy_sha256=digest(policy))
