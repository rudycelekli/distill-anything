import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import Invalid, load, write_new
from distillanything.compiler import prepare_artifact
from distillanything.evaluate import validate_suite
from distillanything.webhook import scaffold_webhook


SPEC = Path(__file__).resolve().parents[1] / "examples/workflows/webhook-scaffold.json"


class WebhookScaffoldTest(unittest.TestCase):
    def test_cli_checks_and_exports_a_replayable_workflow(self):
        with TemporaryDirectory() as temp:
            target = Path(temp) / "export"
            run = subprocess.run([sys.executable, "-m", "distillanything", "scaffold-webhook",
                                  str(SPEC), "--output-dir", str(target)], capture_output=True, check=True)
            report = json.loads(run.stdout)
            self.assertEqual(report, load(target / "checks.json"))
            self.assertEqual(report["status"], "match")
            suite = load(target / "suite.json")
            validate_suite(suite, "issue_webhook")
            self.assertEqual({case["split"] for case in suite["cases"]}, {"development"})
            runner = prepare_artifact(load(target / "artifact.json"), expected_sha256=report["artifact_sha256"])
            results = [runner(json.loads(line)) for line in (target / "inputs.jsonl").read_bytes().splitlines()]
            self.assertEqual([item.status for item in results], ["ok", "ok", "inconclusive"])
            self.assertEqual(results[0].value, {"label": "bug", "repository": "acme/widgets"})
            self.assertEqual(results[1].value, {"label": "unlabeled", "repository": "acme/widgets"})
            self.assertEqual(load(target / "workflow.json")["name"], "issue_webhook")
            with self.assertRaises(FileExistsError):
                scaffold_webhook(load(SPEC), target)
            self.assertEqual(load(target / "checks.json"), report)

    def test_mismatch_blocks_export_and_reports_each_runtime_without_values(self):
        spec = load(SPEC)
        spec["examples"][0]["expected"]["label"] = "private-value"
        with TemporaryDirectory() as temp:
            source, target = Path(temp) / "spec.json", Path(temp) / "export"
            write_new(source, spec)
            run = subprocess.run([sys.executable, "-m", "distillanything", "scaffold-webhook",
                                  str(source), "--output-dir", str(target)], capture_output=True)
            self.assertEqual(run.returncode, 4, run.stderr)
            self.assertFalse(target.exists())
            self.assertNotIn(b"private-value", run.stdout)
            failed = json.loads(run.stdout)["checks"][0]
            self.assertEqual(failed["compiled"], {"status": "ok", "matched": False, "different_fields": ["label"]})
            self.assertEqual(failed["original"], failed["compiled"])

    def test_raw_payloads_and_escaped_paths(self):
        spec = {"version": 1, "name": "escaped", "fields": {"tag": {"pointer": "/a~1b/~0", "steps": ["nfc"]}},
                "examples": [
                    {"id": "good", "input": {"a/b": {"~": "e\u0301"}}, "expected": {"tag": "é"}},
                    {"id": "duplicate", "input": '{"a/b": {"~": "x", "~": "y"}}', "expected": None},
                ]}
        self.assertEqual(scaffold_webhook(spec)[1], 0)
        spec["fields"]["tag"]["pointer"] = "/a~2b"
        with self.assertRaisesRegex(Invalid, "invalid JSON Pointer"):
            scaffold_webhook(spec)

    def test_defaults_are_validated_and_normalized(self):
        spec = load(SPEC)
        spec["fields"]["label"]["default"] = "  UNLABELED  "
        self.assertEqual(scaffold_webhook(spec)[1], 0)
        spec["fields"]["label"]["default"] = None
        with self.assertRaisesRegex(Invalid, "invalid text default"):
            scaffold_webhook(spec)
