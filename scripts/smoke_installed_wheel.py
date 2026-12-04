"""Verify the installed wheel from an empty working directory."""
import argparse
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys


def smoke_review(cli, bundle, example):
    artifact = bundle / "artifact.json"
    artifact_pin = json.loads(artifact.read_bytes())["sha256"]
    suite = json.loads((bundle / "suite.json").read_bytes())
    event = json.loads(example)
    suite["cases"] = []
    for number in range(1, 21):
        suite["cases"].append({"id": f"case-{number}", "cluster": f"cluster-{number}", "split": "holdout",
                               "critical": False, "supported": True, "input": json.dumps({**event, "number": number}),
                               "expected": {"number": number, "draft": False, "base_branch": "main"}})
    Path("review-suite.json").write_text(json.dumps(suite), encoding="utf-8")
    custody = [sys.executable, "-I", "-m", "distillanything.custody"]
    subprocess.run(custody + ["audit-json-groups", str(bundle / "suite.json"), "review-suite.json",
                              "--group-pointer", "/number", "-o", "review-group-audit.json"], check=True)
    assert json.loads(Path("review-group-audit.json").read_bytes())["status"] == "clear"
    development = ["--json-development-suite", str(bundle / "suite.json")]
    frozen = subprocess.check_output(custody + ["freeze", str(artifact), "review-suite.json",
                                               "--artifact-sha256", artifact_pin, "--profile", "mvp",
                                               "--repeats", "1", *development, "--json-group-pointer", "/number",
                                               "-o", "review-lock.json"])
    lock = ["--lock-sha256", json.loads(frozen)["lock_sha256"]]
    lock_document = json.loads(Path("review-lock.json").read_bytes())
    assert lock_document["json_group_audit"]["group_pointer"] == "/number"
    evaluated = subprocess.check_output(custody + ["evaluate", str(artifact), "review-suite.json", "review-lock.json",
                                                  *lock, *development, "-o", "review-report.json"])
    report_pin = json.loads(evaluated)["report_sha256"]
    report_arg = ["--report-sha256", report_pin]
    subprocess.run(custody + ["export", "review-lock.json", "review-report.json", *lock, *report_arg,
                              "--include-p95", "-o", "review-aggregate.json"], check=True)
    receipt = json.loads(Path("review-aggregate.json").read_bytes())
    cohort = receipt["cohorts"]["holdout"]["supported"]
    assert receipt["version"] == 3 and cohort["accepted"] == {"baseline": 20, "candidate": 20}
    assert set(cohort["p95_case_latency_ns"]) == {"baseline", "candidate"}
    assert all(value > 0 for value in cohort["p95_case_latency_ns"].values())

    zero_proof = sha256(b"offline packaging smoke makes no external tool calls").hexdigest()
    zero_costs = {"version": 1, "report_sha256": report_pin,
                  "baseline": {"tools": zero_proof}, "candidate": {"tools": zero_proof}}
    Path("review-zeros.json").write_text(json.dumps(zero_costs), encoding="utf-8")
    zero_pin = json.loads(subprocess.check_output([cli, "digest", "review-zeros.json"]))["sha256"]
    subprocess.run([cli, "cost-template", "review-report.json", *report_arg, "--zero-costs", "review-zeros.json",
                    "--zero-costs-sha256", zero_pin, "-o", "review-costs.json"], check=True)
    costs_pin = json.loads(subprocess.check_output([cli, "digest", "review-costs.json"]))["sha256"]
    measured = subprocess.run([cli, "measure-costs", "review-report.json", "review-costs.json", *report_arg,
                               "--observations-sha256", costs_pin], capture_output=True)
    assert measured.returncode == 3, measured.stderr
    coverage = json.loads(measured.stdout)
    assert coverage["source_counts"] == {"measured": 40, "unknown": 360} and coverage["ledger"] is None
    aggregate = subprocess.run([*measured.args, "--coverage-only"], capture_output=True)
    assert aggregate.returncode == 3
    summary = json.loads(aggregate.stdout)["coverage"]
    for arm in ("baseline", "candidate"):
        assert summary[arm]["tools"]["attempts"] == {"measured": 20}
        assert summary[arm]["human_oversight"]["cases_with_unknown"] == 20


def smoke(source, *, expected_version=None, basic=False):
    if expected_version is not None:
        assert importlib.metadata.version("distill-anything-workflows") == expected_version
    demo = Path("installed-demo")
    ticket = demo / "ticket_extraction"
    artifact = str(ticket / "artifact.json")
    results = demo / "batch.jsonl"
    cli = shutil.which("distill-workflows")
    assert cli, "installed distill-workflows entry point is missing"
    subprocess.run([cli, "demo", "--output-dir", str(demo), "--repeats", "1"], check=True)
    with (ticket / "input.json").open("rb") as inputs:
        subprocess.run([cli, "run-batch", artifact, "-o", str(results)], stdin=inputs, check=True)
    assert json.loads(results.read_bytes())["value"]["priority"] == "high"
    subprocess.run([sys.executable, "-I", "-m", "distillanything.custody", "hash-reference",
                    str(source / "examples/strip_reference.py")], check=True)
    nfc = source / "experiments/unicode-nfc"
    subprocess.run([cli, "verify", str(nfc / "artifact.json"), "--trace", str(nfc / "trace.json")], check=True)
    if not basic:
        recipes = json.loads(subprocess.check_output([cli, "catalog", "--format", "json"]))["recipes"]
        assert {"webhook-priority", "normalize-lines", "repository-inventory"} <= {
            recipe["name"] for recipe in recipes
        }
        subprocess.run([cli, "try", "webhook-priority", "--output-dir", "installed-recipe"], check=True)
        assert json.loads(Path("installed-recipe/checks.json").read_bytes())["status"] == "match"
        recipe_trial = json.loads(subprocess.check_output([cli, "trial-report", "installed-recipe"]))
        assert (recipe_trial["status"], recipe_trial["matched_outputs"], recipe_trial["matched_refusals"]) == ("match", 1, 2)
        draft = json.loads((source / "distillanything/recipes.json").read_bytes())["recipes"][0]
        draft["name"] = "contributor-draft"
        Path("draft-recipe.json").write_text(json.dumps(draft), encoding="utf-8")
        contributor = subprocess.check_output([cli, "check-recipe", "draft-recipe.json"])
        assert json.loads(contributor)["status"] == "match"
        scaffold = Path("installed-scaffold")
        spec = source / "examples/workflows/webhook-scaffold.json"
        outcome = subprocess.check_output(
            [cli, "scaffold-webhook", str(spec), "--output-dir", str(scaffold), "--summary"])
        assert json.loads(outcome) == {
            "version": 1, "scope": "caller-supplied development examples", "status": "match",
            "examples": 3, "matched": 3, "matched_outputs": 2, "matched_refusals": 1,
        }
        checked = json.loads((scaffold / "checks.json").read_bytes())
        assert checked["status"] == "match" and len(checked["checks"]) == 3
        subprocess.run([cli, "verify", str(scaffold / "artifact.json"),
                        "--artifact-sha256", checked["artifact_sha256"]], check=True)
        recheck = subprocess.check_output([cli, "check-suite", str(scaffold / "artifact.json"),
                                           str(scaffold / "suite.json")])
        assert json.loads(recheck)["matched"] == 3
        trial = json.loads(subprocess.check_output([cli, "trial-report", str(scaffold)]))
        assert trial["status"] == "match" and trial["matched_outputs"] == 2 and trial["matched_refusals"] == 1
        assert trial["checkout_commit"] is None
        event = b'{"repository":{"full_name":"acme/widgets"},"issue":{"labels":[]}}\n'
        replay = subprocess.run([cli, "run-batch", str(scaffold / "artifact.json"), "--input-format", "raw"],
                                input=event, capture_output=True, check=True)
        assert json.loads(replay.stdout)["value"] == {"repository": "acme/widgets", "label": "unlabeled"}
        artifact = str(scaffold / "artifact.json")
        input_pin = sha256(event).hexdigest()
        comparison = subprocess.run([cli, "compare-workflows", artifact, artifact, "--input-format", "raw",
                                    "--input-sha256", input_pin],
                                    input=event, capture_output=True, check=True)
        checked_comparison = json.loads(comparison.stdout)
        assert checked_comparison["exact_matches"] == 1 and checked_comparison["input_sha256"] == input_pin
        assert checked_comparison["changed_rows_by_component"] == dict.fromkeys(("status", "value", "reason", "fallback"), 0)
        typed = Path("installed-typed-scaffold")
        typed_spec = Path("typed-spec.json")
        subprocess.run([cli, "init-webhook", "-o", str(typed_spec)], check=True)
        sample = Path("webhook-sample.json")
        sample.write_text('{"items":[{"a/b":false}]}', encoding="utf-8")
        selectors = json.loads(subprocess.check_output([cli, "inspect-webhook", str(sample)]))
        assert selectors == {"version": 1, "fields": [{"pointer": "/items/0/a~1b", "type": "boolean"}],
                             "truncated": False}
        custom = Path("custom-spec.json")
        subprocess.run([cli, "init-webhook", "--sample", str(sample), "--field", "active", "/items/0/a~1b",
                        "-o", str(custom)], check=True)
        assert json.loads(custom.read_bytes())["fields"]["active"]["type"] == "boolean"
        command = [cli, "scaffold-webhook", str(custom), "--output-dir", "custom-workflow"]
        unlabeled = subprocess.run(command, capture_output=True)
        assert unlabeled.returncode == 2
        assert json.loads(unlabeled.stderr)["pointer"] == "/examples/0/expected"
        assert not Path("custom-workflow").exists()
        spec = json.loads(custom.read_bytes())
        spec["examples"][0]["expected"] = {"active": False}
        spec["examples"].append({"id": "missing", "input": {"items": []}, "expected": None})
        custom.write_text(json.dumps(spec), encoding="utf-8")
        subprocess.run(command + ["--summary"], check=True)
        trial = json.loads(subprocess.check_output([cli, "trial-report", "custom-workflow"]))
        assert (trial["status"], trial["matched_outputs"], trial["matched_refusals"]) == ("match", 1, 1)
        editor_schema = json.loads(subprocess.check_output([cli, "schema", "--webhook"]))
        assert editor_schema == json.loads((source / "schemas/webhook-scaffold-v1.schema.json").read_bytes())
        subprocess.run([cli, "scaffold-webhook", str(typed_spec), "--output-dir", str(typed), "--summary"],
                       check=True)
        typed_example = b'{"number":42,"pull_request":{"draft":false,"base":{"ref":"main"}}}\n'
        profile = subprocess.run([cli, "profile-webhook", str(typed_spec)],
                                 input=typed_example, capture_output=True, check=True)
        coverage = json.loads(profile.stdout)
        assert coverage["rows"] == coverage["ready"] == coverage["fields"]["draft"]["matched"] == 1
        replay = subprocess.run([cli, "run-batch", str(typed / "artifact.json"), "--input-format", "raw"],
                                input=typed_example, capture_output=True, check=True)
        output = json.loads(replay.stdout)["value"]
        assert type(output["number"]) is int and output["number"] == 42
        assert output["draft"] is False and output["base_branch"] == "main"
        smoke_review(cli, typed, typed_example)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="checkout containing smoke fixtures")
    parser.add_argument("--expected-version")
    parser.add_argument("--basic", action="store_true", help="run checks supported by earlier releases")
    args = parser.parse_args()
    smoke(args.source, expected_version=args.expected_version, basic=args.basic)
