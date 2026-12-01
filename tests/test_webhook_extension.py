"""Check the installed experimental extension's result and delegation contract."""
import importlib.util
import json
import subprocess
import sys
import unittest

from distillanything.codec import MAX_INPUT


@unittest.skipUnless(importlib.util.find_spec("distill_webhook_native"), "optional PyO3 wheel is absent")
class WebhookExtensionTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "requires POSIX process usage counters")
    def test_isolated_service_counts_server_resources_and_exact_outcomes(self):
        from fractions import Fraction
        from importlib import import_module

        from distill_webhook_native import extract
        from distillanything.compiler import compile_workflow
        from distillanything.ir import parse
        from distillanything.runtime import Outcome
        from experiments.webhook_benchmark import WORKFLOW
        from experiments.webhook_extension_holdout import _file_sha256
        from experiments.webhook_extension_service import measure_service

        success = '{"payload":{"pull_request":{"base":{"ref":"main"}}}}'
        labels = [Outcome("ok", "main"), Outcome("inconclusive", reason="invalid JSON", fallback=True)]
        binary_sha = _file_sha256(import_module(extract.__module__).__file__)
        artifact = compile_workflow(parse(WORKFLOW))
        cell = measure_service([success, "invalid"], labels, artifact, binary_sha, clients=(2,), rounds=2)["2"]
        self.assertEqual(cell["checked_attempts_per_arm"], 4)
        self.assertEqual(cell["accepted_outputs_per_arm"], 2)
        for arm in cell["arms"].values():
            resources = arm["server_resources"]
            self.assertGreater(resources["startup"]["peak_rss_bytes"], 0)
            self.assertGreaterEqual(resources["final"]["peak_rss_bytes"], resources["startup"]["peak_rss_bytes"])
            self.assertGreater(resources["warm_cpu_ns"], 0)
            self.assertEqual(Fraction(resources["warm_cpu_ns_per_accepted"]),
                             Fraction(resources["warm_cpu_ns"], 2))

    def test_http_replay_preserves_output_and_refusal(self):
        from unittest.mock import patch

        from distillanything.runtime import Outcome
        from experiments.webhook_extension_http import measure_http

        labels = {"{}": Outcome("ok", "main"),
                  "invalid": Outcome("inconclusive", reason="invalid JSON", fallback=True)}
        with patch("socket.getfqdn", side_effect=AssertionError("loopback requires no reverse DNS")):
            result = measure_http(list(labels), list(labels.values()), {"reference": labels.__getitem__},
                                  clients=(1, 2), rounds=2)
        self.assertEqual(result["2"]["checked_attempts_per_arm"], 4)
        samples = result["2"]["arms"]["reference"]["row_wall_ns"]
        self.assertEqual([len(round_samples) for round_samples in samples], [2, 2])

    def test_multi_caller_replay_checks_every_shard(self):
        from distillanything.runtime import Outcome
        from experiments.webhook_extension_threads import measure

        values = ["a", "b", "c", "d"]
        expected = [Outcome("ok", value) for value in values]
        result = measure(values, expected, {"control": lambda text: Outcome("ok", text)},
                         thread_counts=(1, 2, 4), rounds=2)
        for measurements in result.values():
            self.assertEqual(measurements["checked_attempts_per_arm"], 8)
            self.assertEqual([len(row) for row in measurements["arms"]["control"]["row_wall_ns"]], [4, 4])
        with self.assertRaisesRegex(ValueError, "disagrees with labels"):
            measure(values, expected, {"bad": lambda text: Outcome("ok", "wrong")},
                    thread_counts=(2,), rounds=1)

    def test_cpu_accounting_keeps_refusals_in_numerator(self):
        from fractions import Fraction

        from distillanything.runtime import Outcome
        from experiments.webhook_extension_cpu import measure

        success = Outcome("ok", "main")
        refusal = Outcome("inconclusive", reason="invalid JSON", fallback=True)
        result = measure(["supported", "invalid"], [success, refusal],
                         {"reference": {"supported": success, "invalid": refusal}.__getitem__},
                         rounds=2)
        self.assertEqual(result["attempts_per_arm"], 4)
        self.assertEqual(result["accepted_per_arm"], 2)
        arm = result["arms"]["reference"]
        self.assertEqual(len(arm["cpu_ns"]), 2)
        self.assertEqual(Fraction(arm["cpu_ns_per_accepted"]), Fraction(sum(arm["cpu_ns"]), 2))
        with self.assertRaisesRegex(ValueError, "did not reproduce"):
            measure(["supported"], [success], {"wrong": lambda _: refusal}, rounds=1)

    def test_fresh_process_comparison_verifies_outputs_and_refusals(self):
        from distillanything.codec import encode
        from distillanything.compiler import compile_workflow
        from distillanything.ir import parse
        from experiments.webhook_benchmark import WORKFLOW
        from experiments.webhook_extension_cold import NATIVE, measure
        from experiments.webhook_source import Case

        artifact = compile_workflow(parse(WORKFLOW))
        raw = '{"payload":{"pull_request":{"base":{"ref":"İ"}}}}'
        cases = [Case(raw, "i\u0307", "a")]
        result = measure(cases, artifact, sizes=(1,), rounds=1)["1"]
        self.assertEqual(result["matched_attempts_per_arm"], 1)
        self.assertGreater(result["arms"][NATIVE]["p95_wall_ns"], 0)
        payload = (raw[:-1] + ',"duplicate":0,"duplicate":1}\n').encode("utf-8")
        command = [sys.executable, "-m", "experiments.webhook_extension_cold", "--child"]
        actual = subprocess.run(command + [NATIVE, encode(artifact).decode("ascii")],
                                input=payload, capture_output=True, check=True)
        self.assertEqual(json.loads(actual.stdout), {"status": "inconclusive", "value": None,
                                                     "reason": "invalid JSON", "fallback": True})

    def test_extract_and_defer(self):
        from distill_webhook_native import extract

        def payload(branch):
            return json.dumps({"payload": {"pull_request": {"base": {"ref": branch}}}}).encode()

        self.assertEqual(extract(payload(" \x1cMAIN\t ")), "main")
        self.assertIsNone(extract(payload("İ")))
        self.assertIsNone(extract(payload("main")[:-1] + b',"other":{"x":0,"\\u0078":1}}'))
        self.assertIsNone(extract(payload("main")[:-1] + b',"other":1e999}'))
        self.assertIsNone(extract(b'{"payload": "\xff"}'))
        raw = payload("main")
        exact = raw + b" " * (MAX_INPUT - len(raw))
        self.assertEqual(extract(exact), "main")
        self.assertIsNone(extract(exact + b"\n"))
