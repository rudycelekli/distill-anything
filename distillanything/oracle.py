"""Verifier-owned exact acceptance checks for bounded workflow outcomes."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .codec import MAX_DOCUMENT, Invalid, encode

_VERIFY_VERSION = "0.1.0a1"
_OUTCOME_FILE = "outcome.json"


@dataclass(frozen=True, slots=True)
class OracleDecision:
    verdict: str
    code: str
    evidence: dict

    @property
    def accepted(self):
        return self.verdict == "ACCEPTED"


class VerifyAnythingOracle:
    """Compare a reviewer-supplied label and observed result with Verify Anything."""

    def __init__(self):
        try:
            from verify_anything import Contract, VerifyAnythingError, __version__, verify
        except ImportError as exc:
            raise Invalid("install Verify Anything 0.1.0a1 in the evaluator environment") from exc
        if __version__ != _VERIFY_VERSION:
            raise Invalid(f"the Verify Anything adapter requires version {_VERIFY_VERSION}")

        self._verify = verify
        self._engine_error = VerifyAnythingError
        self._contract = Contract.from_dict({
            "schema_version": 1,
            "id": "distill-outcome-v1",
            "version": "1.0.0",
            "family": "data",
            "risk": "high",
            "checks": [{
                "id": "exact-outcome",
                "type": "file_equals",
                "mandatory": True,
                "params": {"path": _OUTCOME_FILE, "reference": _OUTCOME_FILE},
            }],
            "allowed_changes": [_OUTCOME_FILE],
            "evidence": {"required_paths": [_OUTCOME_FILE]},
            "limits": {"max_files": 1, "max_file_bytes": MAX_DOCUMENT,
                       "max_total_bytes": MAX_DOCUMENT},
        })

    @property
    def identity(self):
        return {
            "name": "verify-anything",
            "adapter_version": 1,
            "engine_version": _VERIFY_VERSION,
            "contract_sha256": self._contract.sha256,
        }

    def evaluate(self, case, outcome):
        """Evaluate exactly one case without storing its raw values in the receipt."""
        supported = case.get("supported")
        if type(supported) is not bool or "expected" not in case:
            raise Invalid("oracle case needs a supported flag and an expected label")
        if not supported and case["expected"] is not None:
            raise Invalid("unsupported oracle case must have a null expected result")

        expected = {"status": "ok" if supported else "inconclusive", "value": case["expected"]}
        observed = {"status": outcome.status, "value": outcome.value}
        evidence = {"contract_sha256": self._contract.sha256}

        try:
            canonical_expected = encode(expected)
        except Invalid:
            return OracleDecision("INCONCLUSIVE", "invalid_oracle_label", evidence)
        try:
            canonical_observed = encode(observed)
        except Invalid:
            return OracleDecision("REJECTED", "invalid_outcome_value", evidence)
        if max(len(canonical_expected), len(canonical_observed)) > MAX_DOCUMENT:
            return OracleDecision("INCONCLUSIVE", "oracle_byte_limit", evidence)

        try:
            with TemporaryDirectory(prefix="distill-oracle-") as directory:
                root = Path(directory)
                before, after = root / "before", root / "after"
                for tree, data in ((before, canonical_expected), (after, canonical_observed)):
                    tree.mkdir(mode=0o700)
                    path = tree / _OUTCOME_FILE
                    path.write_bytes(data)
                    path.chmod(0o600)
                result = self._verify(self._contract, before=before, after=after)
        except (OSError, self._engine_error):
            return OracleDecision("INCONCLUSIVE", "oracle_unavailable", evidence)

        report = result.to_dict()
        evidence.update({
            "before_sha256": report["snapshots"]["before"],
            "after_sha256": report["snapshots"]["after"],
            "checks": {check["id"]: check["code"] for check in report["checks"]},
        })
        verdict = report["verdict"]
        if verdict == "ACCEPTED":
            return OracleDecision(verdict, "matched", evidence)
        if verdict == "REJECTED":
            return OracleDecision(verdict, "outcome_mismatch", evidence)
        return OracleDecision("INCONCLUSIVE", "oracle_observation_incomplete", evidence)
