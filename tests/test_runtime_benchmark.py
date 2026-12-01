"""Check benchmark coverage and report contracts without timing thresholds."""
import unittest

from distillanything.codec import Invalid
from examples.runtime_benchmark import benchmark


class RuntimeBenchmarkTest(unittest.TestCase):
    def test_paired_runs_retain_refusals_and_raw_timings(self):
        report = benchmark(100, 3)
        nested = report["suites"]["nested_ticket"]
        self.assertEqual(nested["accepted_per_round"] + nested["refused_per_round"], 100)
        self.assertGreater(nested["refused_per_round"], 0)
        self.assertEqual(nested["fallbacks_per_round"]["compiled"], nested["refused_per_round"])
        self.assertEqual(nested["fallbacks_per_round"]["direct"], 0)
        for workload in report["suites"].values():
            for mode in ("warm", "jsonl"):
                for variant in ("direct", "compiled"):
                    self.assertEqual(len(workload[mode][variant]["sample_ns"]), 3)
                    self.assertGreater(workload[mode][variant]["median_records_per_second"], 0)
        self.assertIn("runtime.py", report["source_sha256"])

    def test_limits_are_checked_before_running(self):
        with self.assertRaises(Invalid):
            benchmark(1, 9)
        with self.assertRaises(Invalid):
            benchmark(100, 1)
