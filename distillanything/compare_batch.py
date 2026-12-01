"""Measure the real batch entry points while checking output parity."""
from hashlib import file_digest
from itertools import zip_longest
from pathlib import Path
import platform
from shutil import copyfile
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from .codec import Invalid, digest, fields, is_digest, load, write_new
from .compiler import compile_plan
from .rust_batch import verify_worker

_BLOCK_BYTES = 1024 * 1024
_BACKENDS = ("python", "rust")
_SCOPE = "cold CLI, exact file output parity on this input"


def _sha(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _blocks(stream):
    return iter(lambda: stream.read(_BLOCK_BYTES), b"")


def _same_file(left, right):
    with left.open("rb") as first, right.open("rb") as second:
        return all(a == b for a, b in zip_longest(_blocks(first), _blocks(second)))


def _execute(command, timeout):
    start = perf_counter_ns()
    try:
        run = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise Invalid("batch comparison exceeded the per-invocation timeout") from exc
    return run.returncode, perf_counter_ns() - start


def compare_batch(artifact, inputs, worker, *, trace=None, expected_sha256=None, rounds=5, timeout=120):
    """Return a local Python/Rust comparison receipt and its exit code."""
    if type(rounds) is not int or not 3 <= rounds <= 25:
        raise Invalid("comparison rounds must be between 3 and 25")
    return _compare(artifact, inputs, worker, trace=trace, expected_sha256=expected_sha256,
                    rounds=rounds, timeout=timeout)


def _lower_median(medians):
    return "tie" if medians["python"] == medians["rust"] else min(medians, key=medians.get)


def _validate_receipt(receipt):
    fields(receipt, "version scope artifact_sha256 input_sha256 rust_binary_sha256 rounds environment status "
                    "batch_exit_code records output_sha256 median_wall_ns round_wall_ns lower_median")
    fields(receipt["environment"], "system architecture python")
    fields(receipt["median_wall_ns"], "python rust")
    fields(receipt["round_wall_ns"], "python rust")
    rounds = receipt["rounds"]
    if (type(receipt["version"]) is not int or receipt["version"] != 1
            or receipt["scope"] != _SCOPE or receipt["status"] != "match"
            or type(rounds) is not int or not 3 <= rounds <= 25
            or type(receipt["records"]) is not int or receipt["records"] < 0
            or type(receipt["batch_exit_code"]) is not int or receipt["batch_exit_code"] not in (0, 3)
            or not all(type(value) is str for value in receipt["environment"].values())
            or not all(is_digest(receipt[key]) for key in
                       ("artifact_sha256", "input_sha256", "rust_binary_sha256", "output_sha256"))):
        raise Invalid("invalid matching batch receipt")
    calculated = {}
    for name in _BACKENDS:
        samples = receipt["round_wall_ns"][name]
        if (type(samples) is not list or len(samples) != rounds
                or not all(type(value) is int and 0 < value < 2**63 for value in samples)):
            raise Invalid("invalid batch receipt timing samples")
        calculated[name] = median(samples)
        if (type(receipt["median_wall_ns"][name]) not in (int, float)
                or calculated[name] != receipt["median_wall_ns"][name]):
            raise Invalid("batch receipt median differs from the timing samples")
    if receipt["lower_median"] != _lower_median(calculated):
        raise Invalid("batch receipt winner differs from the timing samples")


def verify_batch_receipt(receipt_path, artifact, inputs, worker, *, trace=None, receipt_sha256=None, timeout=120):
    """Replay both backends once and verify the reported output and file commitments."""
    receipt = load(receipt_path)
    _validate_receipt(receipt)
    commitment = digest(receipt)
    if receipt_sha256 is not None and receipt_sha256 != commitment:
        raise Invalid("batch receipt does not match expected SHA-256")
    observed, code = _compare(artifact, inputs, worker, trace=trace, expected_sha256=receipt["artifact_sha256"],
                              rounds=1, timeout=timeout, commitments=receipt)
    result = {"version": 1, "receipt_sha256": commitment, "scope": "local replay and receipt consistency"}
    if code:
        return {**result, "status": "mismatch", "backend": observed["backend"],
                "observed_output_sha256": observed["observed_output_sha256"]}, 4
    fields_to_match = ("output_sha256", "batch_exit_code", "records")
    replay = {field: observed[field] for field in fields_to_match}
    if any(replay[field] != receipt[field] for field in fields_to_match):
        return {**result, "status": "mismatch", "observed": replay}, 4
    return {**result, "status": "verified", **replay}, 0


def _compare(artifact, inputs, worker, *, trace, expected_sha256, rounds, timeout, commitments=None):
    if type(timeout) is not int or timeout < 1:
        raise Invalid("comparison timeout must be a positive number of seconds")
    artifact = load(artifact)
    trace = load(trace) if trace is not None else None
    candidate, _ = compile_plan(artifact, expected_sha256=expected_sha256, trace=trace)
    worker = Path(worker).resolve(strict=True)
    if not worker.is_file():
        raise Invalid("Rust worker path must be a regular executable file")
    worker_sha = _sha(worker)
    if commitments is not None and worker_sha != commitments["rust_binary_sha256"]:
        raise Invalid("Rust worker does not match the receipt SHA-256")
    if not Path(inputs).is_file():
        raise Invalid("comparison input must be a JSONL file")
    names = _BACKENDS
    samples = {name: [] for name in names}
    with TemporaryDirectory(prefix="distill-batch-comparison-") as directory:
        root = Path(directory)
        input_path, artifact_path = root / "inputs.jsonl", root / "artifact.json"
        copyfile(inputs, input_path)
        input_sha = _sha(input_path)
        if commitments is not None and input_sha != commitments["input_sha256"]:
            raise Invalid("JSONL input does not match the receipt SHA-256")
        worker = verify_worker(worker, candidate)
        write_new(artifact_path, artifact)
        common = [sys.executable, "-m", "distillanything", "run-batch", str(artifact_path), str(input_path),
                  "--artifact-sha256", artifact["sha256"]]
        if trace is not None:
            trace_path = root / "trace.json"
            write_new(trace_path, trace)
            common += ["--trace", str(trace_path)]
        paths = {name: root / f"{name}.jsonl" for name in names}
        output_reference = root / "expected.jsonl"
        anchor_exit = None
        receipt = {"version": 1, "scope": _SCOPE,
                   "artifact_sha256": artifact["sha256"], "input_sha256": input_sha,
                   "rust_binary_sha256": worker_sha, "rounds": rounds,
                   "environment": {"system": platform.system(), "architecture": platform.machine(),
                                   "python": platform.python_version()}}
        for index in range(rounds):
            for name in names if index % 2 == 0 else names[::-1]:
                path = paths[name]
                flags = ["--rust-binary", worker] if name == "rust" else []
                code, elapsed = _execute(common + ["-o", str(path)] + flags, timeout)
                if code not in (0, 3) or not path.is_file():
                    raise Invalid(f"{name} batch comparison failed with exit code {code}")
                if anchor_exit is None:
                    anchor_exit = code
                    path.rename(output_reference)
                    matches = True
                else:
                    matches = code == anchor_exit and _same_file(output_reference, path)
                if not matches:
                    return {**receipt, "status": "mismatch", "backend": name, "round": index + 1,
                            "reference_exit_code": anchor_exit, "observed_exit_code": code,
                            "reference_output_sha256": _sha(output_reference),
                            "observed_output_sha256": _sha(path)}, 4
                samples[name].append(elapsed)
                path.unlink(missing_ok=True)
        if _sha(worker) != worker_sha:
            raise Invalid("Rust worker changed during comparison")
        with output_reference.open("rb") as stream:
            records = sum(block.count(b"\n") for block in _blocks(stream))
        medians = {name: median(timings) for name, timings in samples.items()}
        return {**receipt, "status": "match", "batch_exit_code": anchor_exit, "records": records,
                "output_sha256": _sha(output_reference),
                "median_wall_ns": medians, "round_wall_ns": samples,
                "lower_median": _lower_median(medians)}, 0
