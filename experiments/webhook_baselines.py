"""Fixed-path baselines for a GitHub PullRequestEvent base branch workflow."""
import json
import math

from distillanything.codec import Invalid, decode
from distillanything.runtime import Outcome, check_input

POINTER = "/payload/pull_request/base/ref"


def _unique_object(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise Invalid("duplicate JSON member")
    return record


def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        raise Invalid("non-finite JSON number")
    return value


_DECODER = json.JSONDecoder(object_pairs_hook=_unique_object, parse_float=_finite_float,
                            parse_constant=_finite_float)


def _fused_decode(text, *, use_depth_bound=False):
    try:
        document = _DECODER.decode(text)
        # Opening delimiters inside strings can only overestimate depth.
        # A low count proves the bound without walking the parsed document.
        if use_depth_bound and text.count("{") + text.count("[") <= 64:
            return document
        pending = [(document, 0)]
        while pending:
            container, depth = pending.pop()
            if type(container) is dict:
                children = container.values()
            elif type(container) is list:
                children = container
            else:
                continue
            # At depth 64 even scalar children would exceed the contract.
            if depth == 64 and container:
                raise Invalid("JSON nesting exceeds the depth limit")
            pending.extend((child, depth + 1) for child in children
                           if type(child) in (dict, list))
        return document
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise Invalid("invalid JSON") from exc


def _extract(text, decoder):
    try:
        check_input(text)
        record = decoder(text)
        if type(record) is not dict:
            raise Invalid("JSON object required")
        try:
            value = record["payload"]["pull_request"]["base"]["ref"]
        except (KeyError, TypeError) as exc:
            raise Invalid("JSON Pointer does not resolve") from exc
        if type(value) is not str:
            raise Invalid("JSON Pointer must resolve to text")
        return Outcome("ok", value.strip().lower())
    except Invalid as exc:
        # Mirrors the observable flag on terminal rejection for baseline_once.
        # A fixed direct implementation classifies the refusal in one attempt.
        return Outcome("inconclusive", reason=str(exc), fallback=True)


def strict_fixed_path(text):
    """Use the workflow codec but avoid dispatch and generic JSON Pointer walking."""
    return _extract(text, decode)


def fused_fixed_path(text):
    """Reuse a bound strict parser and skip scalar depth-stack entries."""
    return _extract(text, _fused_decode)


def _bounded_decode(text):
    return _fused_decode(text, use_depth_bound=True)


def depth_bound_fixed_path(text):
    """Skip depth traversal when the raw delimiter count proves the depth bound."""
    return _extract(text, _bounded_decode)


BASELINES = {
    "strict_fixed_path": strict_fixed_path,
    "fused_fixed_path": fused_fixed_path,
    "depth_bound_fixed_path": depth_bound_fixed_path,
}
