"""Cross-language checks for the experimental native webhook worker."""
import json
import os
from pathlib import Path
import unittest

from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from experiments.webhook_benchmark import WORKFLOW
from experiments.webhook_cold_start import measure
from experiments.webhook_native import Worker
from experiments.webhook_source import Case


WORKER = os.environ.get("DISTILL_TEST_NATIVE_WEBHOOK")


def raw_branch(branch):
    return json.dumps({"payload": {"pull_request": {"base": {"ref": branch}}}})


@unittest.skipUnless(WORKER, "set DISTILL_TEST_NATIVE_WEBHOOK to the experimental Rust binary")
class NativeWebhookTest(unittest.TestCase):
    def setUp(self):
        self.python = prepare_artifact(compile_workflow(parse(WORKFLOW)))
        self.native = Worker(Path(WORKER), self.python)
        self.addCleanup(self.native.close, False)

    def test_ascii_fast_path_and_unicode_refusal_fallback(self):
        cases = [raw_branch(" \t\x1cMAIN\x1f "), raw_branch(""), raw_branch("  İΣ  "), raw_branch("é🚀")]
        actual, deferred = self.native.batch(cases)
        self.assertEqual(actual, [self.python(case) for case in cases])
        self.assertEqual(deferred, 2)
        self.assertEqual(actual[0].value, "main")

    def test_validates_entire_document_before_accelerating(self):
        head = raw_branch("Main")[:-1]
        cases = [
            head + ',"unread":{"x":0,"\\u0078":1}}',
            head + ',"unread":1e900}',
            head + ',"unread":5e-999}',
            head + ',"unread":"\\ud800"}',
            head + ',"unread":' + "[" * 63 + "0" + "]" * 63 + "}",
            head + ',"unread":' + "[" * 64 + "0" + "]" * 64 + "}",
            head + ',"unread":"' + "x" * 65_536 + '"}',
        ]
        actual, deferred = self.native.batch(cases)
        self.assertEqual(actual, [self.python(case) for case in cases])
        self.assertGreaterEqual(deferred, 4)
        self.assertEqual([item.status for item in actual],
                         ["inconclusive", "inconclusive", "ok", "ok", "ok", "inconclusive", "inconclusive"])

    def test_multiple_frames_preserve_order(self):
        cases = [raw_branch(f" Branch-{index} ").replace("}", ',"other":"' + "a" * 14_000 + '"}', 1)
                 for index in range(100)]
        actual, deferred = self.native.batch(cases)
        self.assertEqual(deferred, 0)
        self.assertEqual([item.value for item in actual], [f"branch-{index}" for index in range(100)])

    def test_cold_replay_times_and_checks_each_new_worker(self):
        cases = (Case(raw_branch("Main"), "main", "a"), Case(raw_branch("İ"), "i\u0307", "b"))
        result = measure(cases, Path(WORKER), self.python, sizes=(1, 2), rounds=2)
        self.assertEqual(result["1"]["native_deferrals"], [0, 1])
        self.assertEqual(result["2"]["native_deferrals"], [1, 1])
        self.assertEqual(result["2"]["matched_attempts_per_arm"], 4)
        for row in result.values():
            native = row["arms"]["native_lifecycle"]
            self.assertTrue(all(total >= setup for total, setup in zip(native["wall_ns"], row["native_setup_ns"])))
