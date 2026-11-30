"""Strict, bounded JSON and deterministic artifact identity."""
import hashlib
import json
import math
import os
from pathlib import Path

MAX_DOCUMENT = 2_000_000
MAX_REPORT = 64_000_000
MAX_INPUT = 65_536


class Invalid(ValueError):
    """The external request violates a format or execution contract."""


def encode(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                          allow_nan=False).encode("ascii")
    except (TypeError, ValueError, RecursionError) as exc:
        raise Invalid("value is outside the JSON contract") from exc


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate JSON member")
        result[key] = value
    return result


def _float(token):
    value = float(token)
    if not math.isfinite(value):
        raise Invalid("non-finite JSON number")
    return value


def decode(raw, *, max_depth=64):
    try:
        value = json.loads(raw, object_pairs_hook=_pairs, parse_float=_float,
                           parse_constant=_float)
        pending = [(value, 0)]
        while pending:
            item, depth = pending.pop()
            if depth > max_depth:
                raise Invalid("JSON nesting exceeds the depth limit")
            if type(item) is list:
                pending.extend((child, depth + 1) for child in item)
            elif type(item) is dict:
                pending.extend((child, depth + 1) for child in item.values())
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise Invalid("invalid JSON") from exc


def load(path, *, limit=MAX_DOCUMENT):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Invalid("document exceeds byte limit")
    return decode(raw)


def write_new(path, value):
    """Publish a complete file atomically without replacing an existing path."""
    write_new_bytes(path, encode(value) + b"\n")


def write_new_bytes(path, data):
    """Publish complete bytes atomically without replacing an existing path."""
    from tempfile import mkstemp

    destination = Path(path)
    descriptor, temporary = mkstemp(dir=destination.parent, prefix=".distill-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def fields(value, names):
    if type(value) is not dict or value.keys() != set(names.split()):
        raise Invalid("unexpected interface fields")


def is_digest(value):
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
