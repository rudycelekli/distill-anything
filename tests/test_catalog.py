"""Check that the packaged recipes are runnable and safe to export."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from distillanything.catalog import catalog, try_recipe
from distillanything.codec import Invalid, load, write_new
from distillanything.compiler import prepare_artifact


class CatalogTest(unittest.TestCase):
    def test_contributor_recipe_file_checks_and_exports_without_catalog_changes(self):
        from distillanything.catalog import _recipes

        recipe = _recipes()[0]
        recipe["name"] = "custom-webhook"
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source, bundle = root / "recipe.json", root / "bundle"
            write_new(source, recipe)
            command = [sys.executable, "-m", "distillanything", "check-recipe"]
            good = subprocess.run(command + [str(source), "--output-dir", str(bundle)],
                                  check=True, capture_output=True)
            self.assertEqual(json.loads(good.stdout), load(bundle / "checks.json"))
            self.assertEqual(load(bundle / "checks.json")["scope"], "caller-supplied recipe examples")
            self.assertEqual(len(load(bundle / "checks.json")["checks"]), 3)
            trial = subprocess.check_output([sys.executable, "-m", "distillanything", "trial-report", str(bundle)])
            report = json.loads(trial)
            self.assertEqual((report["status"], report["matched_outputs"], report["matched_refusals"]), ("match", 1, 2))

            recipe["cases"][0]["expected"]["value"] = "wrong"
            mismatch, withheld = root / "mismatch.json", root / "withheld"
            write_new(mismatch, recipe)
            failed = subprocess.run(command + [str(mismatch), "--output-dir", str(withheld)], capture_output=True)
            self.assertEqual(failed.returncode, 4)
            self.assertFalse(withheld.exists())
            self.assertFalse(json.loads(failed.stdout)["checks"][0]["matched"])

            recipe["cases"].append(recipe["cases"][0])
            invalid = root / "invalid.json"
            write_new(invalid, recipe)
            denied = subprocess.run(command + [str(invalid)], capture_output=True)
            self.assertEqual(denied.returncode, 2)
            self.assertIn(b"case names must be unique", denied.stderr)
        self.assertNotIn("custom-webhook", [item["name"] for item in catalog()["recipes"]])

    def test_all_recipes_have_unique_names_and_passing_cases(self):
        rows = catalog()["recipes"]
        self.assertEqual(len(rows), len({row["name"] for row in rows}))
        self.assertGreaterEqual(len(rows), 3)
        for row in rows:
            with self.subTest(recipe=row["name"]):
                report, code = try_recipe(row["name"])
                self.assertEqual(code, 0)
                self.assertEqual(len(report["checks"]), row["cases"])
                self.assertTrue(all(item["matched"] for item in report["checks"]))

    def test_export_can_be_replayed_and_preserves_an_existing_directory(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "recipe"
            receipt, _ = try_recipe("webhook-priority", path)
            artifact = prepare_artifact(load(path / "artifact.json"), expected_sha256=receipt["artifact_sha256"])
            inputs = [json.loads(row) for row in (path / "inputs.jsonl").read_text().splitlines()]
            self.assertEqual([artifact(item).value for item in inputs], ["high", None, None])
            with self.assertRaises(FileExistsError):
                try_recipe("webhook-priority", path)
            self.assertEqual(load(path / "checks.json"), receipt)
        with self.assertRaisesRegex(Invalid, "unknown recipe"):
            try_recipe("unknown")

    def test_mismatched_examples_cannot_supply_an_artifact(self):
        from distillanything.catalog import _recipes

        recipe = _recipes()[0]
        recipe["cases"][0]["expected"]["value"] = "wrong"
        with patch("distillanything.catalog._recipes", return_value=[recipe]):
            report, code = try_recipe(recipe["name"], include_artifact=True)
        self.assertEqual((report["status"], code), ("mismatch", 4))
        self.assertNotIn("artifact", report)
        self.assertNotIn("suite", report)
