"""Differential checks for nested extracts and specialized text runners."""
import json
import unittest

from distillanything.codec import MAX_INPUT
from distillanything.compiler import compile_workflow, inspect_workflow, prepare_artifact
from distillanything.ir import WorkflowValidationError, parse
from distillanything.runtime import capture, execute, prepare


def pointer_graph(path, *, observed=False, fallback="none"):
    return {"version": 1, "name": "nested", "permissions": [], "fallback": fallback,
            "output": "extract", "nodes": [
                {"id": "record", "op": "json_object", "args": ["input"], "config": [], "observed": observed},
                {"id": "extract", "op": "json_text_at", "args": ["record"],
                 "config": [path], "observed": observed},
            ]}


class JsonPointerTest(unittest.TestCase):
    def test_default_applies_to_absence_only_even_after_compilation(self):
        graph = pointer_graph("/array/0/name", observed=True)
        graph["nodes"][1]["config"].append("")
        workflow = parse(graph)
        trace = capture(workflow, '{"array":[]}')
        compiled = prepare_artifact(compile_workflow(workflow, trace), trace=trace)
        cases = [
            ('{}', "ok", ""),
            ('{"array":[]}', "ok", ""),
            ('{"array":[{}]}', "ok", ""),
            ('{"array":[{"name":" existing "}] }', "ok", " existing "),
            ('{"array":[{"name":null}]}', "inconclusive", None),
            ('{"array":[{"name":3}]}', "inconclusive", None),
            ('{"array":[null]}', "inconclusive", None),
            ('{"array":null}', "inconclusive", None),
            ('{"array":[], "bad":1, "bad":2}', "inconclusive", None),
        ]
        for payload, status, value in cases:
            with self.subTest(payload=payload):
                interpreted = execute(workflow, payload)
                self.assertEqual(compiled(payload), interpreted)
                self.assertEqual((interpreted.status, interpreted.value), (status, value))
        graph["nodes"][1]["config"] = ["/array/01", "fallback"]
        self.assertEqual(execute(parse(graph), '{"array":[]}').status, "inconclusive")

    def test_prepared_interpreted_and_traced_paths_agree(self):
        examples = [
            ("/extra/info/0/priority", {"extra": {"info": [{"priority": "High"}]}}, "High"),
            ("/a~1b/~0token", {"a/b": {"~token": "found"}}, "found"),
            ("/~01", {"~1": "tilde plus one", "/": "slash"}, "tilde plus one"),
            ("/", {"": ""}, ""),
            ("/array/1", {"array": [None, "✓"]}, "✓"),
            ("/array/01", {"array": {"01": "object keys are exact"}}, "object keys are exact"),
        ]
        for pointer, document, expected in examples:
            with self.subTest(pointer=pointer):
                workflow = parse(pointer_graph(pointer, observed=True))
                data = json.dumps(document, ensure_ascii=False)
                trace = capture(workflow, data)
                self.assertEqual(trace["status"], "ok")
                artifact = compile_workflow(workflow, trace)
                actual = prepare_artifact(artifact, trace=trace)(data)
                self.assertEqual(actual, execute(workflow, data))
                self.assertEqual((actual.status, actual.value), ("ok", expected))
                self.assertEqual(inspect_workflow(workflow, trace)["output"]["type"], "text")

    def test_typed_default_config_requires_canonical_literals(self):
        graph = pointer_graph("/value")
        node = graph["nodes"][1]
        for op, literals in (
            ("json_integer_at", ("true", "0.0", "0e0", "-0", " 0", "0\n", "null")),
            ("json_boolean_at", ("0", '"false"', "False", "false ", "null")),
        ):
            node["op"] = op
            for literal in literals:
                node["config"] = ["/value", literal]
                with self.subTest(op=op, literal=literal), self.assertRaises(WorkflowValidationError) as error:
                    parse(graph)
                self.assertEqual(error.exception.pointer, "/nodes/1/config/1")

    def test_missing_invalid_index_and_nonstrings_are_refused(self):
        for pointer in ("/unknown", "/array/01", "/array/-", "/array/8", "/array/1", "/array/0/more"):
            workflow = parse(pointer_graph(pointer, fallback="baseline_once"))
            data = '{"array":["yes",17]}'
            original = execute(workflow, data)
            actual = prepare_artifact(compile_workflow(workflow))(data)
            self.assertEqual(original.status, "inconclusive")
            self.assertEqual(actual.status, "inconclusive")
            self.assertEqual(actual.reason, original.reason)
            self.assertTrue(actual.fallback)

    def test_invalid_escape_reports_pointer_to_configuration(self):
        for path in ("", "root", "/incomplete~", "/bad~2", "#/a"):
            with self.subTest(path=path), self.assertRaises(WorkflowValidationError) as error:
                parse(pointer_graph(path))
            self.assertEqual(error.exception.pointer, "/nodes/1/config/0")


class TextFastPathTest(unittest.TestCase):
    def test_single_node_matches_interpreter_for_supported_and_invalid_inputs(self):
        for config in (["nfc"], ["lower"], ["line_endings", "strip"]):
            workflow = parse({"version": 1, "name": "text", "permissions": [], "fallback": "none",
                              "output": "out", "nodes": [
                                  {"id": "out", "op": "string_steps", "args": ["input"],
                                   "config": config, "observed": False}]})
            fast = prepare(workflow)
            for value in ("", "  X\r\nY ", "a\u0301", "a" * MAX_INPUT, "a" * (MAX_INPUT + 1),
                          "é" * (MAX_INPUT // 2), "é" * (MAX_INPUT // 2 + 1), "\ud800", None):
                self.assertEqual(fast(value), execute(workflow, value))
