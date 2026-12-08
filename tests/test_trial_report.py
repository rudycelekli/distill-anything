import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import load
from distillanything.trial import _checkout_commit
from distillanything.webhook import scaffold_webhook, webhook_template


class TrialReportTest(unittest.TestCase):
    def test_rechecks_saved_labels_and_only_emits_aggregate_results(self):
        spec = json.loads(webhook_template())
        spec["name"] = "private_workflow"
        spec["examples"][0]["id"] = "private_example"
        with TemporaryDirectory() as temp:
            bundle = Path(temp) / "private_bundle"
            scaffold_webhook(spec, bundle)
            command = [sys.executable, "-m", "distillanything", "trial-report", str(bundle)]
            ok = subprocess.run(command, check=True, capture_output=True)
            self.assertNotIn(b"private", ok.stdout)
            report = json.loads(ok.stdout)
            self.assertEqual(set(report), {"version", "scope", "platform", "python", "distribution_version",
                                          "checkout_commit", "status", "examples", "matched_outputs",
                                          "matched_refusals"})
            self.assertEqual((report["status"], report["examples"], report["matched_outputs"],
                              report["matched_refusals"]), ("match", 3, 2, 1))

            suite = bundle / "suite.json"
            labels = load(suite)
            labels["cases"][0]["expected"]["number"] += 1
            suite.write_text(json.dumps(labels), encoding="utf-8")
            mismatch = subprocess.run(command, capture_output=True)
            self.assertEqual(mismatch.returncode, 4)
            self.assertEqual(json.loads(mismatch.stdout)["matched_outputs"], 1)
            self.assertNotIn(b"private", mismatch.stdout)

            artifact = bundle / "artifact.json"
            changed = load(artifact)
            changed["sha256"] = "0" * 64
            artifact.write_text(json.dumps(changed), encoding="utf-8")
            rejected = subprocess.run(command, capture_output=True)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(rejected.stdout, b"")

    def test_only_supported_checkout_origin_and_full_commit_are_emitted(self):
        origin = {"url": "https://github.com/rudycelekli/distill-anything.git",
                  "vcs_info": {"vcs": "git", "commit_id": "a" * 40, "requested_revision": "private_ref"}}
        self.assertEqual(_checkout_commit(json.dumps(origin)), "a" * 40)
        origin["vcs_info"]["commit_id"] = "private_ref"
        self.assertIsNone(_checkout_commit(json.dumps(origin)))
        origin["vcs_info"]["commit_id"] = "a" * 40
        origin["url"] = "file:///private_directory"
        self.assertIsNone(_checkout_commit(json.dumps(origin)))
        self.assertIsNone(_checkout_commit("invalid"))

    def test_official_archive_install_records_only_an_exact_commit(self):
        pin = "a" * 40
        prefix = "https://github.com/rudycelekli/distill-anything/archive/"
        url = prefix + pin + ".tar.gz"
        origin = {"url": url, "archive_info": {"hashes": {"sha256": "0" * 64}}}
        self.assertEqual(_checkout_commit(json.dumps(origin)), pin)
        for changed in (prefix + "refs/heads/main.tar.gz", prefix + "abc123.tar.gz", url + "?secret=1",
                        url.replace("rudycelekli/", "a-fork/"), url.replace("https://", "http://"),
                        url.replace("github.com/", "github.com.example.net/")):
            with self.subTest(url=changed):
                self.assertIsNone(_checkout_commit(json.dumps({**origin, "url": changed})))
        self.assertIsNone(_checkout_commit(json.dumps({"url": url})))
