"""Load a reviewer-approved direct implementation from exact Python source bytes."""
import hashlib
from pathlib import Path

from .codec import MAX_DOCUMENT, Invalid, is_digest
from .runtime import Outcome

_SOURCE_NAME = "<distill-reviewer-reference>"


def _read_source(path):
    source = Path(path)
    if not source.is_file():
        raise Invalid("reviewer reference must be a regular Python source file")
    with source.open("rb") as stream:
        raw = stream.read(MAX_DOCUMENT + 1)
    if not raw or len(raw) > MAX_DOCUMENT:
        raise Invalid("invalid reviewer reference size")
    return raw


def reference_digest(path):
    """Return the raw-byte SHA-256 for a reviewer-owned reference file."""
    return hashlib.sha256(_read_source(path)).hexdigest()


def load_reference(path, expected_sha256):
    """Execute only the reviewed byte snapshot and bind its run(text) function.

    This is an explicit trusted-code extension of the evaluator. Callers must
    vet the module and run it under their own environment and access controls.
    """
    source = _read_source(path)
    if not is_digest(expected_sha256) or hashlib.sha256(source).hexdigest() != expected_sha256:
        raise Invalid("reviewer reference does not match the locked SHA-256")
    namespace = {"__name__": "distill_reviewer_reference"}
    try:
        code = compile(source, _SOURCE_NAME, "exec", dont_inherit=True)
        exec(code, namespace)
    except (Exception, SystemExit) as exc:
        raise Invalid("reviewer reference could not initialize") from exc
    operation = namespace.get("run")
    if not callable(operation):
        raise Invalid("reviewer reference must export run(text)")

    def run(text):
        try:
            result = operation(text)
        except (Exception, SystemExit) as exc:
            raise Invalid("reviewer reference failed during evaluation") from exc
        if (type(result) is not Outcome or result.status not in ("ok", "inconclusive")
                or type(result.fallback) is not bool
                or (result.reason is not None and type(result.reason) is not str)):
            raise Invalid("reviewer reference must return a valid distillanything.runtime.Outcome")
        return result

    return run
