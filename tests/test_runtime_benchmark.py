"""Check benchmark coverage and report contracts without timing thresholds."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from distillanything.batch import MAX_RECORD_BYTES, stream_batch
from distillanything.codec import Invalid
from distillanything.compiler import compile_workflow, prepare_artifact
from examples.runtime_benchmark import _text_workflow, benchmark
from examples.rust_batch_benchmark import _control, _fixtures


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

    def test_direct_jsonl_control_matches_python_on_mixed_and_boundary_records(self):
        mixed, _, _ = _fixtures(300, True)
        extra = b'\xef\xbb\xbf"bom"\n"\x00a\x00"\x00\n' + b'"' + b"a" * MAX_RECORD_BYTES + b'"\n"tail"'
        data = mixed + extra
        artifact = prepare_artifact(compile_workflow(_text_workflow()))
        expected = BytesIO()
        self.assertGreater(stream_batch(BytesIO(data), expected, artifact), 0)
        with TemporaryDirectory() as tmp:
            source, target = (Path(tmp) / name for name in ("input.jsonl", "output.jsonl"))
            source.write_bytes(data)
            self.assertEqual(_control(source, target, "stdlib"), 3)
            self.assertEqual(target.read_bytes(), expected.getvalue())
