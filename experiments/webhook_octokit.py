"""Verify bare webhook body extraction against pinned Octokit examples."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import urlopen

from distillanything.codec import MAX_INPUT, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_benchmark import WORKFLOW

COMMIT = "aa80c24a3f55354465b8b1438d33dd5602956d0d"
PREFIX = "payload-examples/api.github.com/pull_request/"
RAW = f"https://raw.githubusercontent.com/octokit/webhooks/{COMMIT}"
TREE = f"https://api.github.com/repos/octokit/webhooks/git/trees/{COMMIT}?recursive=1"


def _read(url):
    with urlopen(url, timeout=30) as response:
        return response.read()


def verify():
    listing = json.loads(_read(TREE))
    if listing["truncated"]:
        raise ValueError("Octokit tree listing is incomplete")
    paths = sorted(row["path"] for row in listing["tree"]
                   if row["type"] == "blob" and row["path"].startswith(PREFIX) and row["path"].endswith(".json"))
    if not paths:
        raise ValueError("Octokit tree has no pull request examples")
    workflow = deepcopy(WORKFLOW)
    workflow["nodes"][1]["config"] = ["/pull_request/base/ref"]
    artifact = compile_workflow(parse(workflow))
    runner = prepare_artifact(artifact)
    rows = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for path, raw in zip(paths, pool.map(_read, (f"{RAW}/{path}" for path in paths)), strict=True):
            ref = json.loads(raw)["pull_request"]["base"]["ref"]
            if len(raw) > MAX_INPUT:
                expected = Outcome("inconclusive", reason="input must be UTF-8 text within the byte budget", fallback=True)
            else:
                expected = Outcome("ok", ref.strip().lower())
            actual = runner(raw.decode("utf-8"))
            if actual != expected:
                raise ValueError(f"Octokit example disagrees with the expected outcome: {path}")
            rows.append({"path": path, "sha256": sha256(raw).hexdigest(), "bytes": len(raw), "status": actual.status})
    return {"source_commit": COMMIT, "example_count": len(rows), "artifact_sha256": artifact["sha256"], "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    write_new(parser.parse_args().output, verify())
