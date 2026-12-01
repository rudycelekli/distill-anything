"""Exercise reviewer-owned source through the custody command line."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import Invalid, load, write_new
from distillanything.compiler import compile_workflow
from distillanything.ir import parse
from distillanything.reference import load_reference, reference_digest
from distillanything.runtime import Outcome


APPROVED = b"from distillanything.runtime import Outcome\ndef run(text): return Outcome('ok', text.strip())\n"


class ReviewerReferenceTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX named pipes")
    def test_reference_reader_rejects_special_files(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "not_source.py"
            os.mkfifo(path)
            reply = subprocess.run([sys.executable, "-m", "distillanything.custody", "hash-reference", str(path)],
                                   capture_output=True, timeout=5)
            self.assertEqual(reply.returncode, 2)
            self.assertIn("regular Python source file", json.loads(reply.stderr)["reason"])

    def test_raw_hash_commitment_precedes_any_source_execution(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "reference.py"
            path.write_bytes(APPROVED)
            pin = reference_digest(path)
            runner = load_reference(path, pin)
            self.assertEqual(runner(" x "), Outcome("ok", "x"))
            path.write_bytes(b"raise AssertionError('substituted source ran')\n")
            with self.assertRaisesRegex(Invalid, "locked SHA-256") as error:
                load_reference(path, pin)
            self.assertIsNone(error.exception.__cause__)
            self.assertEqual(runner(" y "), Outcome("ok", "y"))

    def test_invalid_reference_returns_a_structured_error(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "reference.py"
            path.write_bytes(b"def run(text): return 'not an outcome'\n")
            runner = load_reference(path, reference_digest(path))
            with self.assertRaisesRegex(Invalid, "valid.*Outcome"):
                runner("x")
            path.write_bytes(b"raise SystemExit(0)\n")
            with self.assertRaisesRegex(Invalid, "initialize"):
                load_reference(path, reference_digest(path))

    def test_cli_freezes_and_evaluates_actual_direct_source(self):
        graph = {"version": 1, "name": "strip_example", "fallback": "none", "permissions": [],
                 "output": "strip", "nodes": [
                     {"id": "strip", "op": "string_steps", "args": ["input"],
                      "config": ["strip"], "observed": False}]}
        artifact = compile_workflow(parse(graph))
        suite = {"version": 1, "workflow": "strip_example", "cases": [
            {"id": "row", "cluster": "row", "split": "holdout", "supported": True, "critical": False,
             "input": " é ", "expected": "é"}]}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact_path, suite_path, lock_path, reference_path, report_path = (
                str(root / name) for name in ("artifact", "suite", "lock", "reference.py", "report")
            )
            write_new(artifact_path, artifact)
            write_new(suite_path, suite)
            Path(reference_path).write_bytes(APPROVED)
            cli = [sys.executable, "-m", "distillanything.custody"]
            hashed = subprocess.run(cli + ["hash-reference", reference_path], capture_output=True, check=True)
            pin = json.loads(hashed.stdout)["reference_sha256"]
            self.assertEqual(pin, hashlib.sha256(APPROVED).hexdigest())
            frozen = subprocess.run(cli + ["freeze", artifact_path, suite_path, "-o", lock_path,
                                          "--reference-sha256", pin, "--artifact-sha256", artifact["sha256"],
                                          "--repeats", "1"], capture_output=True, check=True)
            lock_pin = json.loads(frozen.stdout)["lock_sha256"]
            command = cli + ["evaluate", artifact_path, suite_path, lock_path,
                             "--lock-sha256", lock_pin, "--reference", reference_path, "-o", report_path]
            evaluated = subprocess.run(command, capture_output=True, check=True)
            report_pin = json.loads(evaluated.stdout)["report_sha256"]
            report = load(report_path)
            self.assertEqual(report["variant_hashes"]["baseline"], pin)
            self.assertEqual(report["variant_hashes"]["original"], artifact["manifest"]["baseline_sha256"])
            self.assertTrue(report["rows"][0]["runs"]["baseline"]["accepted"])
            public = root / "aggregate.json"
            subprocess.run(cli + ["export", lock_path, report_path, "--lock-sha256", lock_pin,
                                  "--report-sha256", report_pin, "--include-p95", "-o", str(public)],
                           capture_output=True, check=True)
            receipt = load(public)
            self.assertEqual(receipt["version"], 3)
            self.assertEqual(receipt["cohorts"]["holdout"]["supported"], {"suppressed": True})
            Path(reference_path).write_bytes(APPROVED + b"\n")
            rejected = subprocess.run(command, capture_output=True)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("locked SHA-256", json.loads(rejected.stderr)["reason"])


if __name__ == "__main__":
    unittest.main()
