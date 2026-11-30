import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from distillanything.codec import Invalid, encode
from distillanything.oracle import VerifyAnythingOracle
from distillanything.runtime import Outcome


class MissingOracleTests(unittest.TestCase):
    def test_unavailable_dependency_fails_closed(self):
        with patch.dict("sys.modules", {"verify_anything": None}):
            with self.assertRaisesRegex(Invalid, "install Verify Anything"):
                VerifyAnythingOracle()

    def test_unqualified_version_fails_closed(self):
        stub = SimpleNamespace(Contract=None, VerifyAnythingError=None, verify=None,
                               __version__="0.0.0")
        with patch.dict("sys.modules", {"verify_anything": stub}):
            with self.assertRaisesRegex(Invalid, "requires version"):
                VerifyAnythingOracle()


@unittest.skipUnless(importlib.util.find_spec("verify_anything"), "Verify Anything SDK is optional")
class VerifyAnythingOracleTests(unittest.TestCase):
    def setUp(self):
        self.oracle = VerifyAnythingOracle()
        self.case = {"supported": True, "expected": {"name": "○", "count": 1}}

    def test_uses_pinned_engine_and_returns_digest_only_evidence(self):
        result = self.oracle.evaluate(self.case, Outcome("ok", {"count": 1, "name": "○"}))
        self.assertTrue(result.accepted)
        self.assertEqual(self.oracle.identity["engine_version"], "0.1.0a1")
        self.assertEqual(result.evidence["contract_sha256"], self.oracle.identity["contract_sha256"])
        self.assertEqual(result.evidence["checks"]["exact-outcome"], "matched")
        self.assertEqual(len(result.evidence["before_sha256"]), 64)
        self.assertNotIn(b"\\u25cb", encode(result.evidence))

    def test_rejects_wrong_status_and_type(self):
        for observed in (Outcome("ok", {"name": "○", "count": True}),
                         Outcome("ok", {"name": "○", "count": 1.0}),
                         Outcome("inconclusive", {"name": "○", "count": 1}),
                         Outcome("ok", {"name": "x", "count": 1})):
            with self.subTest(observed=observed):
                result = self.oracle.evaluate(self.case, observed)
                self.assertEqual((result.verdict, result.code), ("REJECTED", "outcome_mismatch"))
                self.assertEqual(result.evidence["checks"]["exact-outcome"], "mismatch")

    def test_accepts_only_explicit_unsupported_outcome(self):
        case = {"supported": False, "expected": None}
        self.assertTrue(self.oracle.evaluate(case, Outcome("inconclusive", reason="private")).accepted)
        for outcome in (Outcome("ok"), Outcome("inconclusive", "secret")):
            self.assertFalse(self.oracle.evaluate(case, outcome).accepted)

    def test_bad_case_is_rejected_before_invoking_oracle(self):
        with self.assertRaises(Invalid):
            self.oracle.evaluate({"supported": False, "expected": "bad"}, Outcome("inconclusive"))

    def test_verification_error_is_inconclusive_without_exception_data(self):
        with patch.object(self.oracle, "_verify", side_effect=OSError("private location")):
            result = self.oracle.evaluate(self.case, Outcome("ok", self.case["expected"]))
        self.assertEqual((result.verdict, result.code), ("INCONCLUSIVE", "oracle_unavailable"))
        self.assertNotIn("private", repr(result))

    def test_incomplete_sdk_observation_is_inconclusive(self):
        verify = self.oracle._verify

        def lose_after_tree(contract, *, before, after):
            (after / "outcome.json").unlink()
            after.rmdir()
            return verify(contract, before=before, after=after)

        with patch.object(self.oracle, "_verify", side_effect=lose_after_tree):
            result = self.oracle.evaluate(self.case, Outcome("ok", self.case["expected"]))
        self.assertEqual((result.verdict, result.code),
                         ("INCONCLUSIVE", "oracle_observation_incomplete"))
        self.assertIsNone(result.evidence["after_sha256"])
        self.assertEqual(result.evidence["checks"]["exact-outcome"], "snapshot_unavailable")

    def test_cleans_private_staging_on_rejected_result(self):
        with TemporaryDirectory() as parent:
            with patch("distillanything.oracle.TemporaryDirectory",
                       side_effect=lambda **kwargs: TemporaryDirectory(dir=parent, **kwargs)):
                result = self.oracle.evaluate(self.case, Outcome("ok", "private value"))
            self.assertEqual(result.verdict, "REJECTED")
            self.assertEqual(list(Path(parent).iterdir()), [])

    def test_output_that_exceeds_oracle_budget_does_not_reach_engine(self):
        with patch("distillanything.oracle.MAX_DOCUMENT", 64):
            with patch.object(self.oracle, "_verify") as engine:
                result = self.oracle.evaluate(self.case, Outcome("ok", "a" * 65))
        self.assertEqual((result.verdict, result.code), ("INCONCLUSIVE", "oracle_byte_limit"))
        engine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
