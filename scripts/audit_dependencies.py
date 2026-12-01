"""Check public Python resolutions and locked Rust crates against OSV."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


OSV = "https://api.osv.dev/v1/querybatch"
PROJECT = "distill-anything-workflows"
CARGO_LOCKS = (
    "native/line-normalization/Cargo.lock",
    "experiments/native-webhook/Cargo.lock",
    "experiments/native-webhook-py/Cargo.lock",
    "experiments/rust-line-normalization/Cargo.lock",
)


def _python_inventory(report):
    roots = []
    packages = set()
    for item in report["install"]:
        metadata = item["metadata"]
        name = re.sub(r"[-_.]+", "-", metadata["name"].lower())
        if name == PROJECT:
            roots.append(metadata["version"])
            continue
        origin = urlsplit(item["download_info"]["url"])
        if origin.scheme != "https" or origin.netloc != "files.pythonhosted.org":
            raise ValueError("dependency audit accepts only public PyPI distributions")
        packages.add(("PyPI", name, metadata["version"]))
    if len(roots) != 1:
        raise ValueError("pip report must contain exactly one Distill Anything installation")
    return roots[0], packages


def _rust_inventory(raw):
    crates = set()
    for package in tomllib.loads(raw.decode("utf-8"))["package"]:
        if "source" not in package:
            continue
        if package["source"] != "registry+https://github.com/rust-lang/crates.io-index":
            raise ValueError("dependency audit accepts only public crates.io registry locks")
        crates.add(("crates.io", package["name"], package["version"]))
    return crates


def _audit(packages):
    ordered = sorted(packages)
    queries = [{"package": {"ecosystem": ecosystem, "name": name}, "version": version}
               for ecosystem, name, version in ordered]
    request = Request(OSV, data=json.dumps({"queries": queries}).encode("utf-8"),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        document = json.load(response)
    results = document.get("results")
    if type(results) is not list or len(results) != len(ordered):
        raise ValueError("OSV response does not cover the exact dependency inventory")
    audited = {}
    for package, row in zip(ordered, results, strict=True):
        if type(row) is not dict or row.keys() - {"vulns"}:
            raise ValueError("OSV response contains incomplete or unrecognized results")
        advisories = row.get("vulns", [])
        if type(advisories) is not list or any(
            type(v) is not dict or type(v.get("id")) is not str or not v["id"] for v in advisories
        ):
            raise ValueError("OSV response contains an invalid advisory")
        audited[package] = sorted({v["id"] for v in advisories})
    return audited


def audit(root, core_report, mcp_report):
    groups = {}
    for extra, report in (("core", core_report), ("mcp", mcp_report)):
        version, packages = _python_inventory(report)
        runtime = {key: report["environment"][key] for key in (
            "implementation_name", "python_full_version", "platform_system", "platform_machine")}
        groups[extra] = {"project_version": version, "runtime": runtime, "packages": packages}
    for path in CARGO_LOCKS:
        raw = (root / path).read_bytes()
        groups[path] = {"lock_sha256": sha256(raw).hexdigest(), "packages": _rust_inventory(raw)}
    packages = set.union(*(group["packages"] for group in groups.values()))
    advisories = _audit(packages)
    for group in groups.values():
        group["packages"] = [{"ecosystem": package[0], "name": package[1], "version": package[2],
                              "advisories": advisories[package]} for package in sorted(group["packages"])]
    return {"version": 1, "provider": OSV, "checked_utc": datetime.now(timezone.utc).date().isoformat(),
            "unique_packages": len(advisories), "affected_packages": sum(bool(ids) for ids in advisories.values()),
            "scopes": groups}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core_report", type=Path)
    parser.add_argument("mcp_report", type=Path)
    args = parser.parse_args()
    result = audit(Path(__file__).resolve().parents[1], json.loads(args.core_report.read_bytes()),
                   json.loads(args.mcp_report.read_bytes()))
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(1 if result["affected_packages"] else 0)
