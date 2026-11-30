"""Validate the installed-command demo's evidence and exit contract."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from distillanything.codec import load
from distillanything.compiler import compile_plan
from distillanything.demo_report import render_html


class DemoTest(unittest.TestCase):
    def test_demo_runs_offline_and_publishes_replayable_evidence(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "evidence"
            cli = [sys.executable, "-m", "distillanything", "demo", "--repeats", "1"]
            command = cli + ["--output-dir", str(directory)]
            result = subprocess.run(command, capture_output=True, check=True)
            summary = json.loads(result.stdout)
            self.assertEqual(summary["kind"], "synthetic_offline_demo")
            self.assertEqual(summary["decision"], "INCONCLUSIVE")
            self.assertEqual(sum(row["cases"] for row in summary["families"].values()), 319)
            for name, row in summary["families"].items():
                self.assertEqual(row["holdout_accepted"], {"baseline": 30, "candidate": 30, "direct": 30})
                compile_plan(load(directory / name / "artifact.json"),
                             trace=load(directory / name / "trace.json"))
            html_before = (directory / "report.html").read_bytes()
            self.assertIn(b"<title>Distill Anything Workflows demo</title>", html_before)
            self.assertIn(b"319 offline cases", html_before)
            self.assertNotIn(b"<script", html_before)
            index_before = (directory / "index.json").read_bytes()
            repeated = subprocess.run(command, capture_output=True)
            self.assertEqual(repeated.returncode, 2)
            self.assertEqual((directory / "index.json").read_bytes(), index_before)
            self.assertEqual((directory / "report.html").read_bytes(), html_before)
            summary["families"]["ticket_extraction"]["example"]["value"] = "<b>ticket</b>"
            escaped = render_html(summary)
            self.assertIn("&lt;b&gt;ticket&lt;/b&gt;", escaped)
            self.assertNotIn("<b>ticket</b>", escaped)

    def test_demo_without_output_directory_runs_read_only(self):
        result = subprocess.run([sys.executable, "-m", "distillanything", "demo", "--repeats", "1"],
                                capture_output=True, check=True)
        self.assertIsNone(json.loads(result.stdout)["evidence_directory"])


    def test_text_format_lists_comparison_axes(self):
        result = subprocess.run([sys.executable, "-m", "distillanything", "demo",
                                 "--repeats", "1", "--format", "text"],
                                capture_output=True, check=True)
        report = result.stdout.decode("utf-8")
        self.assertIn("319 offline cases across 3 workflows", report)
        self.assertIn("Direct median", report)
        self.assertIn("Production quality and cost savings remain unverified.", report)
