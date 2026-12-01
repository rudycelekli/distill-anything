"""Workflow diagnostics, static inspection and schema CLI checks."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from distillanything.codec import load, write_new
from distillanything.compiler import compile_workflow, inspect_workflow
from distillanything.ir import OPS, STEPS, WorkflowValidationError, parse
from distillanything.runtime import capture
from distillanything.schema import webhook_schema, workflow_schema
from examples.benchmark import workflow


class InspectionTest(unittest.TestCase):
    def test_inspect_plans_without_running_and_checks_trace_commitments(self):
        original = workflow("ticket", ("priority", "summary"))
        trace = capture(original, '{"priority":"High","summary":"x"}')
        with patch("distillanything.runtime.execute", side_effect=AssertionError("workflow ran")):
            initial = inspect_workflow(original)
            verified = inspect_workflow(original, trace)
        self.assertEqual(initial["trace_status"], "required")
        self.assertEqual(initial["plan"]["node_count"], 7)
        self.assertEqual(initial["plan_if_trace_verified"]["node_count"], 5)
        self.assertEqual(verified["trace_status"], "verified")
        self.assertEqual(verified["output"], {"id": "output", "type": "record"})
        self.assertEqual(verified["plan"]["passes"], compile_workflow(original, trace)["manifest"]["passes"])
        self.assertNotIn("plan_if_trace_verified", verified)
        bad_trace = dict(trace, workflow_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "matching successful trace"):
            inspect_workflow(original, bad_trace)

    def test_disconnected_checks_still_appear_and_count(self):
        original = workflow("stripping").document()
        for node in original["nodes"]:
            node["observed"] = False
        result = inspect_workflow(parse(original))
        self.assertEqual(result["trace_status"], "not_required")
        self.assertFalse(result["nodes"][0]["on_output_path"])
        self.assertTrue(result["nodes"][1]["on_output_path"])
        self.assertEqual(result["plan"]["node_count"], 1)

    def test_cli_reports_pointer_for_dangling_reference(self):
        original = workflow("stripping").document()
        original["nodes"][0]["args"] = ["does_not_exist"]
        with self.assertRaises(WorkflowValidationError) as error:
            parse(original)
        self.assertEqual(error.exception.pointer, "/nodes/0/args/0")
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "workflow.json"
            write_new(path, original)
            run = subprocess.run([sys.executable, "-m", "distillanything", "inspect", str(path)],
                                 capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stderr)["pointer"], "/nodes/0/args/0")

    def test_schema_matches_registry_and_exports_from_cli(self):
        schema = workflow_schema()
        path = Path(__file__).resolve().parents[1] / "schemas" / "workflow-v1.schema.json"
        self.assertEqual(load(path), schema)
        nodes = schema["$defs"]["node"]
        self.assertEqual(set(nodes["properties"]["op"]["enum"]), set(OPS))
        constraints = {rule["if"]["properties"]["op"]["const"]: rule["then"]["properties"]["config"]
                       for rule in nodes["allOf"]}
        self.assertEqual(set(constraints), set(OPS))
        self.assertEqual(set(constraints["string_steps"]["items"]["enum"]), STEPS)
        run = subprocess.run([sys.executable, "-m", "distillanything", "schema"], check=True,
                             capture_output=True)
        self.assertEqual(json.loads(run.stdout), schema)

    def test_webhook_schema_exports_from_the_cli(self):
        path = Path(__file__).resolve().parents[1] / "schemas" / "webhook-scaffold-v1.schema.json"
        schema = webhook_schema()
        self.assertEqual(load(path), schema)
        self.assertEqual(schema["$defs"]["selector"]["properties"]["steps"]["items"]["enum"], sorted(STEPS))
        run = subprocess.run([sys.executable, "-m", "distillanything", "schema", "--webhook"],
                             capture_output=True, check=True)
        self.assertEqual(json.loads(run.stdout), schema)

    def test_example_can_be_inspected_and_traced(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "workflows"
        source = parse(load(example / "ticket.workflow.json"))
        trace = capture(source, load(example / "ticket.input.json"))
        self.assertEqual(inspect_workflow(source, trace)["plan"]["node_count"], 3)
        self.assertEqual(trace["status"], "ok")
