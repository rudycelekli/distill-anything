import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from distillanything.codec import Invalid, decode, digest, encode, write_new
from distillanything.compiler import PASSES, compile_plan, compile_workflow, run
from distillanything.economics import CATEGORIES, break_even, summarize
from distillanything.evaluate import _upper_harm, evaluate
from distillanything.ir import parse
from distillanything.runtime import capture, execute
from examples.benchmark import FAMILIES, make_suite, node, workflow


class CompilerTest(unittest.TestCase):
    def setUp(self):
        self.source = workflow("ticket_extraction", FAMILIES["ticket_extraction"])
        self.text = '{"priority":" High  ","summary":"保留  "}'
        self.trace = capture(self.source, self.text)
        self.artifact = compile_workflow(self.source, self.trace)

    def test_round_trip_20_workflows(self):
        for index in range(20):
            baseline = workflow(f"workflow_{index}", ("left", f"right_{index}"))
            self.assertEqual(parse(decode(encode(baseline.document()))), baseline)

    def test_compile_reproduces_artifact_and_pass_lineage(self):
        self.assertEqual(self.artifact, compile_workflow(self.source, deepcopy(self.trace)))
        body = self.artifact["manifest"]
        self.assertEqual([r["pass"] for r in body["passes"]], list(PASSES))
        self.assertEqual([r["nodes_after"] for r in body["passes"]], [7, 6, 5])
        self.assertEqual(body["passes"][-1]["after"], body["candidate_sha256"])
        self.assertEqual(body["baseline_sha256"], body["rollback_sha256"])
        self.assertNotIn("保留", str(self.trace))
        self.assertEqual(run(self.artifact, self.text).value, {"priority": "high", "summary": "保留  "})

    def test_passes_can_be_compiled_and_differentially_tested(self):
        for passes in ((), ("extract",), ("deduplicate",), ("fuse",),
                       ("extract", "deduplicate"), ("extract", "fuse"), PASSES):
            candidate, _ = compile_plan(compile_workflow(self.source, self.trace, passes))
            for value in (self.text, "{}", "no json", '["list"]'):
                self.assertEqual(execute(candidate, value), execute(self.source, value))

    def test_fusion_preserves_multiple_consumers_and_mandatory_checks(self):
        graph = workflow("text").document()
        graph["nodes"] = [
            node("normalized", "string_steps", ["input"], ["line_endings"], False),
            node("stripped", "string_steps", ["normalized"], ["strip"], False),
            node("both", "bundle", ["normalized", "stripped"], ["a", "b"], False),
            node("must_validate", "json_object", ["input"], (), False),
        ]
        graph["output"] = "both"
        baseline = parse(graph)
        candidate, _ = compile_plan(compile_workflow(baseline))
        self.assertEqual(candidate, baseline)
        self.assertEqual(execute(candidate, "not json").status, "inconclusive")

    def test_fallback_and_rollback(self):
        result = run(self.artifact, "{}")
        self.assertEqual(result.status, "inconclusive")
        self.assertTrue(result.fallback)
        self.assertIsNone(result.value)
        _, baseline = compile_plan(self.artifact)
        self.assertFalse(execute(baseline, "{}").fallback)

    def test_trace_required_and_bound_to_source(self):
        mutations = (
            lambda t: t["events"].pop(),
            lambda t: t["events"][0].update(arguments_sha256="f" * 64),
            lambda t: t["events"][0].update(effect="network"),
            lambda t: t.update(output_sha256="0" * 64),
            lambda t: t.update(workflow_sha256="0" * 64),
        )
        for mutate in mutations:
            trace = deepcopy(self.trace)
            mutate(trace)
            with self.assertRaises(Invalid):
                compile_workflow(self.source, trace)
        for trace in (None, capture(self.source, "{}")):
            with self.assertRaises(Invalid):
                compile_workflow(self.source, trace)

    def test_tampered_or_capability_expanded_bundle_is_rejected(self):
        artifact = deepcopy(self.artifact)
        artifact["manifest"]["candidate"]["permissions"] = ["network"]
        with self.assertRaises(Invalid):
            run(artifact, self.text)
        artifact["manifest"]["candidate_sha256"] = digest(artifact["manifest"]["candidate"])
        artifact["sha256"] = digest(artifact["manifest"])
        with self.assertRaises(Invalid):
            run(artifact, self.text)

    def test_validation_rejects_cycles_and_unknown_calls(self):
        for overrides in ({"op": "shell"}, {"args": ["object_a"]}, {"args": ["not_defined"]}):
            broken = self.source.document()
            broken["nodes"][0].update(overrides)
            with self.assertRaises(Invalid):
                parse(broken)

    def test_nested_json_does_not_break_extraction_parity(self):
        for depth in (63, 64, 65, 70, 1_500):
            value = '{"priority":"ok","summary":"ok","other":' + "[" * depth + "0" + "]" * depth + "}"
            candidate, _ = compile_plan(self.artifact)
            self.assertEqual(execute(self.source, value), execute(candidate, value))

    def test_depth_duplicate_nonfinite_and_oversize(self):
        for text in ('{"x":1,"x":2}', '{"x":Infinity}', '{"x":1e999}', "[" * 67 + "]" * 67):
            with self.assertRaises(Invalid):
                decode(text)
        for text in ("a" * 65_537, "\ud800"):
            self.assertEqual(run(self.artifact, text).status, "inconclusive")

    def test_codec_counts_scalar_and_empty_children_at_depth_limit(self):
        for raw in ("0", "[]", "{}"):
            self.assertEqual(encode(decode(raw, max_depth=0)), raw.encode())
        for raw in ("[0]", "[[]]", '{"x":{}}'):
            with self.assertRaises(Invalid):
                decode(raw, max_depth=0)
            self.assertEqual(encode(decode(raw, max_depth=1)), raw.encode())

    def test_codec_preserves_string_and_byte_encoding_rules(self):
        self.assertEqual(decode(' \t {"x":"é"}\r\n'), {"x": "é"})
        for encoding in ("utf-8-sig", "utf-16", "utf-32"):
            self.assertEqual(decode('{"x":"é"}'.encode(encoding)), {"x": "é"})
        for raw in ('\ufeff{"x":"é"}', '{"a":1,"\\u0061":2}', "[1e9999]", "[NaN]"):
            with self.assertRaisesRegex(Invalid, "invalid JSON"):
                decode(raw)


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        self.source = workflow("text_normalization")
        self.suite = make_suite(self.source.name)
        self.trace = capture(self.source, self.suite["cases"][0]["input"])
        self.artifact = compile_workflow(self.source, self.trace)

    def test_small_perfect_holdout_is_inconclusive(self):
        result = evaluate(self.artifact, self.suite, trace=self.trace, repeats=1)
        self.assertEqual(result["decision"], "INCONCLUSIVE")
        holdout = result["splits"]["holdout"]
        self.assertEqual((holdout["supported"], holdout["clusters"], holdout["candidate_rate"]), (30, 6, 1.0))
        self.assertLess(holdout["cluster_weighted_lcb95"], -0.05)
        self.assertIn("extract", result["timing_comparisons"])

    def test_evaluator_rejects_two_agreeing_wrong_implementations(self):
        original = self.source.document()
        original["nodes"][-1]["config"] = ["lower"]
        wrong = parse(original)
        artifact = compile_workflow(wrong, capture(wrong, self.suite["cases"][0]["input"]))
        result = evaluate(artifact, self.suite, repeats=1)
        self.assertEqual(result["decision"], "REJECT")
        self.assertEqual(result["splits"]["holdout"]["baseline_rate"], 0)
        self.assertEqual(result["splits"]["holdout"]["candidate_rate"], 0)

    def test_critical_failure_blocks_even_with_perfect_holdout(self):
        case = next(case for case in self.suite["cases"] if case["split"] == "safety")
        case["expected"] = "mismatch"
        result = evaluate(self.artifact, self.suite, repeats=1)
        self.assertEqual(result["decision"], "REJECT")
        self.assertEqual(result["splits"]["holdout"]["candidate_rate"], 1)
        self.assertIn(case["id"], result["splits"]["holdout"]["critical_failures"])

    def test_split_contamination_rejected(self):
        self.suite["cases"][0]["split"] = "holdout"
        with self.assertRaises(Invalid):
            evaluate(self.artifact, self.suite, repeats=1)

    def test_cluster_bound(self):
        self.assertGreater(_upper_harm(0, 58), 0.05)
        self.assertLess(_upper_harm(0, 59), 0.05)
        self.assertGreater(_upper_harm(1, 100), _upper_harm(0, 100))
        self.assertEqual(_upper_harm(5, 5), 1.0)


class DeliveryTest(unittest.TestCase):
    def test_all_outcome_costs_and_break_even(self):
        costs = dict.fromkeys(CATEGORIES, 0)
        ledger = [{"status": status, "costs": dict(costs, compute=10, allocated_development=2)}
                  for status in ("accepted", "rejected", "inconclusive")]
        result = summarize(ledger)
        self.assertEqual((result["fully_loaded_per_accepted"], result["marginal_per_accepted"]), ("36", "30"))
        self.assertIsNone(summarize(ledger[1:])["fully_loaded_per_accepted"])
        self.assertIsNone(break_even(10, 1, 2, 0, 10)["payback_months"])
        self.assertEqual(break_even(21, 10, 3, 1, 1)["payback_months"], "7/2")

    def test_publish_without_overwrite_and_cli_rollback(self):
        with TemporaryDirectory() as root:
            directory = Path(root)
            source = workflow("test")
            write_new(directory / "workflow", source.document())
            write_new(directory / "input", " x\r ")
            with self.assertRaises(FileExistsError):
                write_new(directory / "input", "different")
            cli = [sys.executable, "-m", "distillanything"]
            workflow_file, input_file, trace_file, artifact_file = (
                str(directory / name) for name in ("workflow", "input", "trace", "artifact")
            )
            for args in (["trace", workflow_file, input_file, "-o", trace_file],
                         ["compile", workflow_file, "--trace", trace_file, "-o", artifact_file]):
                subprocess.run(cli + args, check=True, capture_output=True)
            for cmd in ("run", "rollback"):
                process = subprocess.run(cli + [cmd, str(directory / "artifact"), str(directory / "input")],
                                         check=True, capture_output=True)
                self.assertEqual(json.loads(process.stdout)["value"], "x")


if __name__ == "__main__":
    unittest.main()
