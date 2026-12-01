from io import BytesIO
import json
import unittest
from unittest.mock import patch

from scripts.audit_dependencies import _audit, _python_inventory, _rust_inventory


class DependencyAuditTest(unittest.TestCase):
    def test_inventory_rejects_sources_outside_public_registries(self):
        report = {"install": [
            {"metadata": {"name": "distill_anything_workflows", "version": "0.5.0a6"}},
            {"metadata": {"name": "Dependency_Name", "version": "1.0"},
             "download_info": {"url": "https://files.pythonhosted.org/packages/dependency.whl"}},
        ]}
        self.assertEqual(_python_inventory(report), ("0.5.0a6", {("PyPI", "dependency-name", "1.0")}))
        report["install"][1]["download_info"]["url"] = "file:///local/dependency.whl"
        with self.assertRaisesRegex(ValueError, "public PyPI"):
            _python_inventory(report)
        cargo = b'[[package]]\nname="local"\nversion="1.0.0"\nsource="git+https://example.test/source"\n'
        with self.assertRaisesRegex(ValueError, "crates.io"):
            _rust_inventory(cargo)

    def test_audit_reports_matches_and_rejects_incomplete_responses(self):
        packages = {("crates.io", "example", "1.0.0"), ("PyPI", "example", "2")}
        for response in ({"results": [{}]}, {"results": [{"next_page_token": "pending"}, {}]},
                         {"results": [{}, {"vulns": [{"failed": True}]}]}):
            with (self.subTest(response=response),
                  patch("scripts.audit_dependencies.urlopen", return_value=BytesIO(json.dumps(response).encode())),
                  self.assertRaises(ValueError)):
                _audit(packages)
        response = {"results": [{"vulns": [{"id": "fixture-advisory"}]}, {}]}
        with patch("scripts.audit_dependencies.urlopen", return_value=BytesIO(json.dumps(response).encode())) as fetch:
            result = _audit(packages)
        self.assertEqual(result, {("PyPI", "example", "2"): ["fixture-advisory"],
                                  ("crates.io", "example", "1.0.0"): []})
        request = json.loads(fetch.call_args.args[0].data)
        self.assertEqual({query["package"]["ecosystem"] for query in request["queries"]}, {"PyPI", "crates.io"})
