"""Verifier-owned exact acceptance checks for bounded workflow outcomes."""
import hashlib
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .codec import MAX_DOCUMENT, Invalid, digest, encode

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


def _envelopes(case, outcome):
    if type(case) is not dict or type(case.get("supported")) is not bool or "expected" not in case:
        raise Invalid("oracle case needs a supported flag and an expected label")
    supported = case["supported"]
    if not supported and case["expected"] is not None:
        raise Invalid("unsupported oracle case must have a null expected result")
    return ({"status": "ok" if supported else "inconclusive", "value": case["expected"]},
            {"status": outcome.status, "value": outcome.value})


def _encode_exact(envelope):
    pending = [(envelope, 0)]
    while pending:
        value, depth = pending.pop()
        kind = type(value)
        if depth > 64:
            raise Invalid("exact oracle JSON depth exceeded")
        if kind is dict and all(type(key) is str for key in value):
            pending.extend((item, depth + 1) for item in value.values())
        elif kind is list:
            pending.extend((item, depth + 1) for item in value)
        elif kind not in (str, int, float, bool, type(None)):
            raise Invalid("exact oracle requires native JSON types")
    return encode(envelope)


class ExactJSONOracle:
    """Compare reviewer-held labels against canonical JSON outcome envelopes."""

    @property
    def identity(self):
        return {"name": "exact-json", "adapter_version": 1, "engine_version": "1",
                "contract_sha256": digest({
                    "schema": "distill-exact-json-v1", "supported_status": "ok",
                    "unsupported_status": "inconclusive", "unsupported_value": None,
                    "codec": "distill-canonical-json-v1", "strict_json_types": True, "max_depth": 64,
                    "envelope_byte_limit": MAX_DOCUMENT,
                })}

    def evaluate(self, case, outcome):
        expected, observed = _envelopes(case, outcome)
        evidence = {"contract_sha256": self.identity["contract_sha256"]}
        try:
            expected_bytes = _encode_exact(expected)
        except Invalid:
            return OracleDecision("INCONCLUSIVE", "invalid_oracle_label", evidence)
        try:
            observed_bytes = _encode_exact(observed)
        except Invalid:
            return OracleDecision("REJECTED", "invalid_outcome_value", evidence)
        if max(len(expected_bytes), len(observed_bytes)) > MAX_DOCUMENT:
            return OracleDecision("INCONCLUSIVE", "oracle_byte_limit", evidence)
        evidence.update(expected_sha256=hashlib.sha256(expected_bytes).hexdigest(),
                        observed_sha256=hashlib.sha256(observed_bytes).hexdigest())
        if expected_bytes == observed_bytes:
            return OracleDecision("ACCEPTED", "matched", evidence)
        return OracleDecision("REJECTED", "outcome_mismatch", evidence)


def make_oracle(name):
    if name == "exact-json":
        return ExactJSONOracle()
    if name == "verify-anything":
        return VerifyAnythingOracle()
    raise Invalid("unsupported oracle engine")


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
        expected, observed = _envelopes(case, outcome)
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
