"""Ordered streaming, output limits, and CLI publication regression tests."""
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from distillanything.batch import stream_batch
from distillanything.codec import DocumentTooLarge, encode, new_output, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome


def _artifact():
    ir = {"version": 1, "name": "stripper", "output": "stripped", "permissions": [],
          "fallback": "none", "nodes": [{"id": "stripped", "op": "string_steps", "args": ["input"],
                                        "config": ["strip"], "observed": False}]}
    return compile_workflow(parse(ir))


def _cli(path, *args):
    return [sys.executable, "-m", "distillanything", "run-batch", str(path), *args]


def _records(raw):
    return [json.loads(line) for line in raw.splitlines()]


class BatchTest(unittest.TestCase):
    def test_raw_input_preserves_text_and_recovers_after_invalid_records(self):
        source = BytesIO(b'  raw "\\text"  \r\n\n\xff\n' + b"x" * 65_537 + b"\nlast\r")
        result = BytesIO()
        failures = stream_batch(source, result, lambda value: Outcome("ok", value), raw_input=True)
        rows = _records(result.getvalue())
        self.assertEqual(failures, 2)
        self.assertEqual([row["value"] for row in rows], ['  raw "\\text"  ', "", None, None, "last\r"])
        self.assertEqual(rows[2]["reason"], "expected a UTF-8 text line")
        self.assertIn("byte budget", rows[3]["reason"])

    def test_raw_webhooks_match_the_wrapped_batch_output(self):
        from distillanything.catalog import try_recipe

        report, _ = try_recipe("webhook-priority", include_artifact=True)
        payloads = ['{"payload":{"tickets":[{"priority":"  HIGH  "}]}}',
                    '{"payload":{"tickets":[]}}', '{"bad":1,"bad":2}',
                    '{"payload":{"tickets":[{"priority":" ÉLEVÉ "}]}}']
        with TemporaryDirectory() as tmp:
            artifact = Path(tmp) / "artifact.json"
            target = Path(tmp) / "output.jsonl"
            write_new(artifact, report["artifact"])
            wrapped = b"\n".join(encode(payload) for payload in payloads)
            raw = "\r\n".join(payloads).encode("utf-8")
            reference = subprocess.run(_cli(artifact), input=wrapped, capture_output=True)
            replay = subprocess.run(_cli(artifact, "--input-format", "raw", "-o", str(target)),
                                    input=raw, capture_output=True)
            self.assertEqual((reference.returncode, replay.returncode), (3, 3))
            self.assertEqual(target.read_bytes(), reference.stdout)
            self.assertEqual([row["value"] for row in _records(reference.stdout)], ["high", None, None, "élevé"])
            bad_mode = subprocess.run(_cli(artifact, "--input-format", "raw", "--rust-binary", "missing"),
                                      input=raw, capture_output=True)
            self.assertEqual(bad_mode.returncode, 2)
            self.assertIn(b"requires --input-format json-string", bad_mode.stderr)

    def test_one_result_per_physical_line_and_continues_past_oversize(self):
        source = BytesIO(b'" one "\r\n\n{"wrong":1}\n' + b"x" * 130 + b'\n" last "')
        result = BytesIO()
        with patch("distillanything.batch.MAX_RECORD_BYTES", 16):
            refused = stream_batch(source, result, prepare_artifact(_artifact()))
        rows = _records(result.getvalue())
        self.assertEqual([row["line"] for row in rows], list(range(1, 6)))
        self.assertEqual([row["value"] for row in rows], ["one", None, None, None, "last"])
        self.assertEqual(rows[3]["reason"], "JSONL input record exceeds the wire byte limit")
        self.assertEqual(refused, 3)

    def test_size_and_wire_encoding_are_distinct(self):
        source = BytesIO(b'"\xff"\n' + encode("x" * 65_537) + b'\n"ok"\n')
        result = BytesIO()
        self.assertEqual(stream_batch(source, result, prepare_artifact(_artifact())), 2)
        first, second, third = _records(result.getvalue())
        self.assertEqual(first["reason"], "expected a UTF-8 JSON string")
        self.assertIn("byte budget", second["reason"])
        self.assertEqual(third["value"], "ok")

    def test_oversize_result_is_a_controlled_refusal(self):
        output = BytesIO()
        with patch("distillanything.batch.MAX_DOCUMENT", 200):
            failures = stream_batch(BytesIO(b'"a"\n"b"\n'), output,
                                    lambda value: Outcome("ok", "x" * 300 if value == "a" else "b"))
        first, second = _records(output.getvalue())
        self.assertEqual(failures, 1)
        self.assertIsNone(first["value"])
        self.assertIn("output byte limit", first["reason"])
        self.assertEqual(second["value"], "b")

    def test_bounded_encoding_preserves_canonical_output(self):
        value = {"z": [True, None, "東京"], "a": 1.2}
        data = encode(value)
        self.assertEqual(encode(value, limit=len(data)), data)
        with self.assertRaises(DocumentTooLarge):
            encode(value, limit=len(data) - 1)

    def test_cli_reports_partial_refusals_and_preserves_existing_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact, source, target = (root / name for name in ("artifact.json", "source", "target"))
            compiled = _artifact()
            write_new(artifact, compiled)
            source.write_bytes(b'" hi "\nnope\n" bye "\n')
            command = _cli(artifact, str(source), "-o", str(target), "--artifact-sha256", compiled["sha256"])
            first = subprocess.run(command, capture_output=True)
            self.assertEqual(first.returncode, 3)
            self.assertEqual(first.stdout, b"")
            evidence = target.read_bytes()
            self.assertEqual([row["value"] for row in _records(evidence)], ["hi", None, "bye"])
            repeated = subprocess.run(command, capture_output=True)
            self.assertEqual(repeated.returncode, 2)
            self.assertEqual(target.read_bytes(), evidence)
            missing = root / "unused"
            tampered = subprocess.run(_cli(artifact, "-o", str(missing), "--artifact-sha256", "0" * 64),
                                      input=b'"value"\n', capture_output=True)
            self.assertEqual(tampered.returncode, 2)
            self.assertFalse(missing.exists())

    def test_stdout_is_visible_before_the_producer_closes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact.json"
            write_new(path, _artifact())
            with subprocess.Popen(_cli(path), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as process:
                try:
                    queue = Queue()
                    Thread(target=lambda: queue.put(process.stdout.readline()), daemon=True).start()
                    process.stdin.write(b'" one "\n')
                    process.stdin.flush()
                    first = json.loads(queue.get(timeout=5))
                    self.assertEqual(first["value"], "one")
                    process.stdin.write(b'"two"')
                    process.stdin.close()
                    self.assertEqual(json.loads(process.stdout.readline())["value"], "two")
                    self.assertEqual(process.wait(timeout=5), 0)
                finally:
                    if process.poll() is None:
                        process.kill()

    def test_failed_input_stream_cannot_publish_partial_output(self):
        class InterruptedStream(BytesIO):
            def readline(self, size=-1):
                if self.tell():
                    raise OSError("read interrupted")
                return super().readline(size)

        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "batch.jsonl"
            with self.assertRaisesRegex(OSError, "read interrupted"):
                with new_output(target) as output:
                    stream_batch(InterruptedStream(b'"ok"\n'), output, prepare_artifact(_artifact()))
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [])
