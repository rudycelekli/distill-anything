"""Prepare an aggregate developer-trial report from a local webhook bundle."""
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from platform import python_version, system
import re

from .checks import check_suite
from .codec import Invalid, decode, load


_DISTRIBUTION = "distill-anything-workflows"
_TRIAL_REPOSITORY = "https://github.com/rudycelekli/distill-anything.git"


def _checkout_commit(origin):
    try:
        download = decode(origin or "")
    except Invalid:
        return None
    if type(download) is not dict or download.get("url") != _TRIAL_REPOSITORY:
        return None
    vcs = download.get("vcs_info")
    commit = vcs.get("commit_id") if type(vcs) is dict and vcs.get("vcs") == "git" else None
    return commit if type(commit) is str and re.fullmatch("[0-9a-f]{40}", commit) else None


def trial_report(directory):
    """Verify a local artifact and summarize exact outcomes without workflow identifiers."""
    directory = Path(directory)
    try:
        installed = distribution(_DISTRIBUTION)
    except PackageNotFoundError:
        installed = None
    suite = load(directory / "suite.json")
    checked = check_suite(load(directory / "artifact.json"), suite)
    examples = suite["cases"]
    passed, refused = 0, 0
    for example, result in zip(examples, checked["checks"], strict=True):
        if result["matched"]:
            passed += example["supported"]
            refused += not example["supported"]
    report = {
        "version": 1,
        "scope": "local exact-label trial",
        "platform": system(),
        "python": python_version(),
        "distribution_version": installed.version if installed is not None else None,
        "checkout_commit": _checkout_commit(installed.read_text("direct_url.json")) if installed is not None else None,
        "status": checked["status"],
        "examples": len(examples),
        "matched_outputs": passed,
        "matched_refusals": refused,
    }
    return report, 0 if checked["status"] == "match" else 4
