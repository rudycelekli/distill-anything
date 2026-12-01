"""Check that the packaged recipes are runnable and safe to export."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from distillanything.catalog import catalog, try_recipe
from distillanything.codec import Invalid, load
from distillanything.compiler import prepare_artifact


class CatalogTest(unittest.TestCase):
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
