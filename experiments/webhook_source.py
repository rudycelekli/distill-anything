"""Sample authentic Public Events records from one pinned GH Archive hour.

The archives contain GitHub Events API records rather than captured webhook
HTTP deliveries. Raw inputs and repository identities stay in memory.
"""

from dataclasses import dataclass, field
import gzip
from hashlib import file_digest, sha256
import json
from math import isfinite
from pathlib import Path


MAX_INPUT_BYTES = 65_536
MAX_JSON_DEPTH = 64


@dataclass(frozen=True)
class Case:
    raw: str = field(repr=False)
    expected: str = field(repr=False)
    repo: str = field(repr=False)


@dataclass(frozen=True)
class Sample:
    cases: tuple[Case, ...] = field(repr=False)
    archive_sha256: str
    eligible_repos: int
    eligible_events: int


def _unique_members(pairs):
    members = {}
    for key, value in pairs:
        if key in members:
            raise ValueError("duplicate JSON member")
        members[key] = value
    return members


def _finite_number(token):
    value = float(token)
    if not isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def _label(raw):
    try:
        text = raw.decode("utf-8")
        event = json.loads(text, object_pairs_hook=_unique_members,
                           parse_float=_finite_number, parse_constant=_finite_number)
        if type(event) is not dict or event.get("type") != "PullRequestEvent":
            return None
        repo_id = event["repo"]["id"]
        ref = event["payload"]["pull_request"]["base"]["ref"]
        if type(repo_id) is not int or repo_id <= 0 or type(ref) is not str:
            return None
        pending = [(event, 0)]
        while pending:
            node, depth = pending.pop()
            if depth > MAX_JSON_DEPTH:
                return None
            if type(node) is list:
                pending.extend((item, depth + 1) for item in node)
            elif type(node) is dict:
                pending.extend((item, depth + 1) for item in node.values())
    except (KeyError, TypeError, ValueError, RecursionError):
        return None
    return Case(text, ref.strip().lower(), str(repo_id))


def _raw_events(stream):
    # One extra byte is needed for the archive LF and another to detect oversize.
    read_limit = MAX_INPUT_BYTES + 2
    while line := stream.readline(read_limit):
        raw = line.removesuffix(b"\n")
        if len(raw) <= MAX_INPUT_BYTES:
            yield raw
        else:
            while line and not line.endswith(b"\n"):
                line = stream.readline(read_limit)


def sample(limit: int, archive: Path, seed: str, exclude=frozenset()) -> Sample:
    """Rank distinct repos, keeping the lowest-ranked eligible event per repo.

    Eligibility and sampling use an independent standard-library labeler.
    Counts describe eligible records and repositories after exclusions. The
    archive digest commits to the exact compressed bytes.
    """
    if type(limit) is not int or limit <= 0 or not isinstance(seed, str) or not seed:
        raise ValueError("sampling requires a positive limit and a nonempty seed")
    key = sha256(seed.encode("utf-8")).digest()
    representatives = {}
    eligible_events = 0
    with Path(archive).open("rb") as compressed:
        archive_digest = file_digest(compressed, "sha256").hexdigest()
        compressed.seek(0)
        with gzip.GzipFile(fileobj=compressed) as stream:
            for raw in _raw_events(stream):
                case = _label(raw)
                if case is None or case.repo in exclude:
                    continue
                eligible_events += 1
                rank = sha256(key + b"event\0" + raw).digest()
                previous = representatives.get(case.repo)
                if previous is None or rank < previous[0]:
                    representatives[case.repo] = (rank, case)
    ordered_repos = sorted(representatives, key=lambda repo: (
        sha256(key + b"repo\0" + repo.encode("ascii")).digest(), repo
    ))
    return Sample(tuple(representatives[repo][1] for repo in ordered_repos[:limit]),
                  archive_digest, len(ordered_repos), eligible_events)
