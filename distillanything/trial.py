"""Prepare an aggregate developer-trial report from a local workflow bundle."""
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from platform import python_version, system
import re

from .checks import check_suite, summarize_checks
from .codec import MAX_REPORT, Invalid, decode, load


_DISTRIBUTION = "distill-anything-workflows"
_TRIAL_REPOSITORY = "https://github.com/rudycelekli/distill-anything"
_COMMIT = r"[0-9a-f]{40}"
_TRIAL_ARCHIVE = re.compile(rf"{re.escape(_TRIAL_REPOSITORY)}/archive/({_COMMIT})\.tar\.gz")


def _checkout_commit(origin):
    try:
        download = decode(origin or "")
    except Invalid:
        return None
    if type(download) is not dict or type(download.get("url")) is not str:
        return None
    if download["url"] == _TRIAL_REPOSITORY + ".git":
        vcs = download.get("vcs_info")
        commit = vcs.get("commit_id") if type(vcs) is dict and vcs.get("vcs") == "git" else None
        return commit if type(commit) is str and re.fullmatch(_COMMIT, commit) else None
    if type(download.get("archive_info")) is dict and "vcs_info" not in download:
        archive = _TRIAL_ARCHIVE.fullmatch(download["url"])
        if archive is not None:
            return archive[1]
    return None


def trial_report(directory):
    """Verify a local artifact and summarize exact outcomes without workflow identifiers."""
    directory = Path(directory)
    try:
        installed = distribution(_DISTRIBUTION)
    except PackageNotFoundError:
        installed = None
    suite = load(directory / "suite.json", limit=MAX_REPORT)
    checked = check_suite(load(directory / "artifact.json"), suite)
    report = {
        "version": 1,
        "scope": "local exact-label trial",
        "platform": system(),
        "python": python_version(),
        "distribution_version": installed.version if installed is not None else None,
        "checkout_commit": _checkout_commit(installed.read_text("direct_url.json")) if installed is not None else None,
        **summarize_checks(checked, suite),
    }
    return report, 0 if checked["status"] == "match" else 4
