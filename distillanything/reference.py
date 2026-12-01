"""Load a reviewer-approved direct implementation from exact Python source bytes."""
import hashlib
import os
from pathlib import Path
import stat

from .codec import MAX_DOCUMENT, Invalid, is_digest
from .runtime import Outcome

_SOURCE_NAME = "<distill-reviewer-reference>"


def _read_source(path):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(Path(path), flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Invalid("reviewer reference must be a regular Python source file")
        raw = stream.read(MAX_DOCUMENT + 1)
    if not raw or len(raw) > MAX_DOCUMENT:
        raise Invalid("invalid reviewer reference size")
    return raw


def reference_digest(path):
    """Return the raw-byte SHA-256 for a reviewer-owned reference file."""
    return hashlib.sha256(_read_source(path)).hexdigest()


def validate_outcome(result):
    if (type(result) is not Outcome or result.status not in ("ok", "inconclusive")
            or type(result.fallback) is not bool
            or (result.reason is not None and type(result.reason) is not str)):
        raise Invalid("evaluator arm must return a valid distillanything.runtime.Outcome")


def load_reference(path, expected_sha256, *, validate=True):
    """Execute only the reviewed byte snapshot and bind its run(text) function.

    This is an explicit trusted-code extension of the evaluator. Callers must
    vet the module and run it under their own environment and access controls.
    The paired evaluator uses the raw callable and validates after timing.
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
    if not validate:
        return operation

    def run(text):
        try:
            result = operation(text)
        except (Exception, SystemExit) as exc:
            raise Invalid("reviewer reference failed during evaluation") from exc
        validate_outcome(result)
        return result

    return run
