"""Require byte-for-byte parity between Python and the optional Rust worker."""
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Queue
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from distillanything.batch import MAX_RECORD_BYTES
from distillanything.codec import MAX_INPUT, Invalid, digest, encode, new_output, write_new
from distillanything.compare_batch import compare_batch, verify_batch_receipt
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.rust_batch import stream_rust_batch


WORKER = os.environ.get("DISTILL_TEST_RUST_BINARY")


def _artifact(steps=("line_endings", "strip"), *, fallback="none"):
    workflow = parse({
        "version": 1, "name": "normalize", "output": "clean", "permissions": [],
        "fallback": fallback, "nodes": [
            {"id": "clean", "op": "string_steps", "args": ["input"],
             "config": list(steps), "observed": False},
        ],
    })
    return compile_workflow(workflow)


def _result(line, value):
    return encode({"line": line, "status": "ok", "value": value, "reason": None, "fallback": False}) + b"\n"


def _records(data):
    return [json.loads(line) for line in data.splitlines()]


class RustBatchPublicationTest(unittest.TestCase):
    def test_comparison_records_mismatch_without_a_timing_winner(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            artifact, source, worker = (root / name for name in ("artifact.json", "inputs.jsonl", "worker"))
            write_new(artifact, _artifact())
            source.write_bytes(b'"one"\n')
            worker.write_bytes(b"worker identity")

            def execute(command, _timeout):
                output = Path(command[command.index("-o") + 1])
                value = "different" if "--rust-binary" in command else "one"
                output.write_bytes(_result(1, value))
                return 0, 100

            with patch("distillanything.compare_batch.verify_worker", return_value=str(worker)), \
                    patch("distillanything.compare_batch._execute", side_effect=execute):
                receipt, code = compare_batch(artifact, source, worker, rounds=3)
            self.assertEqual((code, receipt["status"], receipt["backend"]), (4, "mismatch", "rust"))
            self.assertNotEqual(receipt["reference_output_sha256"], receipt["observed_output_sha256"])
            self.assertNotIn("lower_median", receipt)

    def test_partial_output_then_protocol_error_cannot_publish(self):
        script = (
            "import sys\n"
            "source = sys.stdin.buffer\n"
            "source.read(int.from_bytes(source.read(4), 'big'))\n"
            f"sys.stdout.buffer.write({_result(1, 'one') + b'broken'!r})\n"
        )
        with TemporaryDirectory() as directory:
            target = Path(directory) / "output.jsonl"
            child = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE)
            try:
                with patch("distillanything.rust_batch.subprocess.Popen", return_value=child):
                    with self.assertRaisesRegex(Invalid, "Rust worker"), new_output(target) as output:
                        stream_rust_batch(BytesIO(b'"one"\n"two"\n'), output,
                                          prepare_artifact(_artifact()), "test worker")
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)
            self.assertEqual(list(Path(directory).iterdir()), [])


@unittest.skipUnless(WORKER, "set DISTILL_TEST_RUST_BINARY to a built Rust worker")
class RustBatchParityTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.binary = Path(WORKER).resolve()
        self.artifact = self.root / "normalize.json"
        self.compiled = _artifact()
        write_new(self.artifact, self.compiled)

    def _command(self, *args, rust=False, artifact=None):
        command = [sys.executable, "-m", "distillanything", "run-batch",
                   str(artifact or self.artifact), *map(str, args)]
        if rust:
            command.extend(["--rust-binary", str(self.binary)])
        return command

    def test_compare_batch_cli_preserves_matched_refusals(self):
        source = self.root / "inputs.jsonl"
        source.write_bytes(b'" one "\n{"bad":1}\n" last "')
        result = subprocess.run(
            [sys.executable, "-m", "distillanything", "compare-batch", str(self.artifact), str(source),
             "--rust-binary", str(self.binary), "--rounds", "3"],
            capture_output=True, timeout=30, check=True,
        )
        receipt = json.loads(result.stdout)
        self.assertEqual((receipt["status"], receipt["records"], receipt["batch_exit_code"]), ("match", 3, 3))
        self.assertEqual({name: len(rows) for name, rows in receipt["round_wall_ns"].items()},
                         {"python": 3, "rust": 3})
        receipt_path = self.root / "receipt.json"
        write_new(receipt_path, receipt)
        verify = [sys.executable, "-m", "distillanything", "verify-batch-receipt",
                  str(receipt_path), str(self.artifact), str(source), "--rust-binary", str(self.binary)]
        replay = subprocess.run(verify + ["--receipt-sha256", digest(receipt)],
                                capture_output=True, timeout=30, check=True)
        proof = json.loads(replay.stdout)
        self.assertEqual((proof["status"], proof["batch_exit_code"], proof["records"]), ("verified", 3, 3))
        self.assertEqual(proof["output_sha256"], receipt["output_sha256"])
        wrong_worker = self.root / "other-worker"
        wrong_worker.write_bytes(b"mismatched binary")
        with patch("distillanything.compare_batch.verify_worker") as launch:
            with self.assertRaisesRegex(Invalid, "Rust worker does not match"):
                verify_batch_receipt(receipt_path, self.artifact, source, wrong_worker)
            launch.assert_not_called()
        receipt["output_sha256"] = "0" * 64
        receipt_path.write_bytes(encode(receipt))
        replay = subprocess.run(verify, capture_output=True, timeout=30)
        self.assertEqual(replay.returncode, 4)
        self.assertEqual(json.loads(replay.stdout)["status"], "mismatch")
        receipt["median_wall_ns"]["python"] += 1
        receipt_path.write_bytes(encode(receipt))
        with self.assertRaisesRegex(Invalid, "median differs"):
            verify_batch_receipt(receipt_path, self.artifact, source, self.binary)
        receipt["median_wall_ns"]["python"] -= 1
        receipt_path.write_bytes(encode(receipt))
        source.write_bytes(b'"different"\n')
        with patch("distillanything.compare_batch.verify_worker") as launch:
            with self.assertRaisesRegex(Invalid, "JSONL input does not match"):
                verify_batch_receipt(receipt_path, self.artifact, source, self.binary)
            launch.assert_not_called()

    def _compare_stdout(self, source, *, status):
        python = subprocess.run(self._command(), input=source, capture_output=True, timeout=30)
        rust = subprocess.run(self._command(rust=True), input=source, capture_output=True, timeout=30)
        self.assertEqual((python.returncode, python.stderr), (status, b""))
        self.assertEqual((rust.returncode, rust.stderr), (status, b""))
        self.assertEqual(rust.stdout, python.stdout)
        return _records(rust.stdout)

    def test_worker_protocol_accelerates_valid_rows_and_defers_invalid_rows(self):
        request = b'" \\u001c\\u007f\\ud83d\\ude00\\r\\nright\\r "\r\n{"x":0}\n'
        frame = len(request).to_bytes(4, "big") + request
        process = subprocess.run([str(self.binary), "--framed"], input=frame + b"\0" * 4,
                                 capture_output=True, timeout=15, check=True)
        self.assertEqual(process.stdout, _result(1, "\x7f😀\nright") + b"\n")

    def test_uniform_unicode_and_json_refusals_match_on_stdout(self):
        spaces = [chr(codepoint) for codepoint in range(sys.maxunicode + 1) if chr(codepoint).isspace()]
        texts = [
            "", "".join(spaces), "\ufeff\t\r\n\r\u200b", "\u2028internal\u2029",
            "left\r\nright\rcenter\nend",
            "".join(map(chr, range(32))) + "\x7f🧪é日本語",
        ]
        texts.extend(f"{space}A{space}B{space}" for space in spaces)
        random_points = random.Random(94701)
        texts.extend(f" \r\n{chr(random_points.randrange(sys.maxunicode + 1))}\t" for _ in range(256))
        valid = b"".join(encode(text) + b"\n" for text in texts)
        literal = json.dumps("  東京🧪\r\n fin  ", ensure_ascii=False).encode("utf-8") + b"\r\n"
        refused = [
            b"", b"\t\r", b"null", b"0", b"true", b"{}", b"[]",
            b'{"x":1,"x":2}', b"[" * 66 + b"0" + b"]" * 66,
            b"9" * 5_000, b"1e9999", b"NaN", b'"unterminated', b'"\\z"', b'"raw\x01control"',
            b'"ok" "extra"', b'"\\ud800"', b'"\\udfff"', b'"\\ud800A"', b'"\xff"', b"\xef\xbb\xbf\"x\"",
            b'"\xe0\x80\x80"',
        ]
        source = valid + literal + b"\n".join(refused) + b'\n" last "'
        rows = self._compare_stdout(source, status=3)
        self.assertEqual(rows[len(texts)]["value"], "東京🧪\n fin")
        self.assertEqual(rows[-1], json.loads(_result(len(rows), "last")))
        self.assertEqual([row["line"] for row in rows], list(range(1, len(rows) + 1)))
        self.assertTrue(all(row["status"] == "inconclusive" for row in rows[len(texts) + 1:-1]))

    def test_file_batches_at_decoded_and_wire_limits_and_after_oversize(self):
        exact_wire = b'"' + b"\\u0000" * MAX_INPUT + b'"\r\n'
        above_wire = exact_wire[:-2] + b" \r\n"
        self.assertEqual(len(exact_wire), MAX_RECORD_BYTES)
        self.assertEqual(len(above_wire), MAX_RECORD_BYTES + 1)
        source = self.root / "source.jsonl"
        source.write_bytes(
            exact_wire * 3 + above_wire
            + b" " * (2 * MAX_RECORD_BYTES + 11) + b"\n"
            + encode("é" * (MAX_INPUT // 2)) + b"\n"
            + encode("é" * (MAX_INPUT // 2) + "x") + b"\n"
            + b'" after refusals "\n'
            + b"x" * (MAX_RECORD_BYTES + 1)
        )
        targets = [self.root / "python.jsonl", self.root / "rust.jsonl"]
        for target, rust in zip(targets, (False, True), strict=True):
            command = self._command(source, "-o", target, "--artifact-sha256",
                                    self.compiled["sha256"], rust=rust)
            process = subprocess.run(command, capture_output=True, timeout=30)
            self.assertEqual((process.returncode, process.stdout, process.stderr), (3, b"", b""))
        self.assertEqual(targets[0].read_bytes(), targets[1].read_bytes())
        rows = _records(targets[1].read_bytes())
        self.assertEqual([row["line"] for row in rows], list(range(1, 10)))
        self.assertEqual([row["status"] for row in rows],
                         ["ok"] * 3 + ["inconclusive"] * 2 + ["ok", "inconclusive", "ok", "inconclusive"])
        for index in (3, 4, 8):
            self.assertEqual(rows[index]["reason"], "JSONL input record exceeds the wire byte limit")
        self.assertEqual(rows[6]["reason"], "input must be UTF-8 text within the byte budget")
        self.assertEqual(rows[7]["value"], "after refusals")

    def test_empty_and_unterminated_single_record_match(self):
        self.assertEqual(self._compare_stdout(b"", status=0), [])
        rows = self._compare_stdout(b'" \\u0085x "', status=0)
        self.assertEqual(rows, [json.loads(_result(1, "x"))])

    def test_valid_baseline_once_artifact_preserves_nonfallback_result(self):
        alternate = self.root / "fall-back.json"
        write_new(alternate, _artifact(fallback="baseline_once"))
        data = b'" one "\n["unsupported"]\n" two "'
        python = subprocess.run(self._command(artifact=alternate), input=data, capture_output=True, timeout=30)
        rust = subprocess.run(self._command(artifact=alternate, rust=True), input=data, capture_output=True, timeout=30)
        self.assertEqual((python.returncode, python.stderr), (3, b""))
        self.assertEqual((rust.returncode, rust.stderr), (3, b""))
        self.assertEqual(rust.stdout, python.stdout)
        self.assertEqual(_records(rust.stdout)[0], json.loads(_result(1, "one")))

    def test_unsupported_artifact_and_bad_pin_fail_before_opening_the_input(self):
        alternate = self.root / "unsupported.json"
        write_new(alternate, _artifact(("strip", "line_endings")))
        source = self.root / "missing-input.jsonl"
        target = self.root / "not-created.jsonl"
        unsupported = subprocess.run(self._command(source, "-o", target, artifact=alternate, rust=True),
                                     capture_output=True, timeout=30)
        self.assertEqual((unsupported.returncode, unsupported.stdout), (2, b""))
        self.assertRegex(json.loads(unsupported.stderr)["reason"].lower(), r"rust|accelerat|line_endings")
        self.assertFalse(target.exists())
        bad_pin = subprocess.run(self._command(source, "-o", target, "--artifact-sha256", "0" * 64, rust=True),
                                 capture_output=True, timeout=30)
        self.assertEqual((bad_pin.returncode, bad_pin.stdout), (2, b""))
        self.assertIn("expected SHA-256", json.loads(bad_pin.stderr)["reason"])
        self.assertFalse(target.exists())

    def test_missing_or_incompatible_worker_does_not_publish(self):
        target = self.root / "not-created.jsonl"
        for binary in (self.root / "nonexistent", Path(sys.executable)):
            with self.subTest(binary=binary.name):
                result = subprocess.run(self._command("-o", target, "--rust-binary", binary),
                                        input=b'"ok"\n', capture_output=True, timeout=30)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertEqual(json.loads(result.stderr)["status"], "error")
                self.assertFalse(target.exists())

    def test_accelerated_stdout_delivers_each_result_before_stdin_closes(self):
        with subprocess.Popen(self._command(rust=True), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as process:
            outputs = Queue()
            def read_results():
                for line in process.stdout:
                    outputs.put(line)

            reader = Thread(target=read_results, daemon=True)
            reader.start()
            try:
                process.stdin.write(b'" one "\n')
                process.stdin.flush()
                self.assertEqual(outputs.get(timeout=10), _result(1, "one"))
                process.stdin.write(b'"two"')
                process.stdin.close()
                self.assertEqual(outputs.get(timeout=10), _result(2, "two"))
                self.assertEqual(process.wait(timeout=10), 0)
                self.assertEqual(process.stderr.read(), b"")
            finally:
                if process.poll() is None:
                    process.kill()
                reader.join(timeout=10)
