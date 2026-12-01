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

from .codec import Invalid, load, write_new
from .compiler import compile_plan
from .rust_batch import verify_worker

_BLOCK_BYTES = 1024 * 1024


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
    if type(timeout) is not int or timeout < 1:
        raise Invalid("comparison timeout must be a positive number of seconds")
    artifact = load(artifact)
    trace = load(trace) if trace is not None else None
    candidate, _ = compile_plan(artifact, expected_sha256=expected_sha256, trace=trace)
    worker = verify_worker(worker, candidate)
    worker_sha = _sha(worker)
    if not Path(inputs).is_file():
        raise Invalid("comparison input must be a JSONL file")
    names = ("python", "rust")
    samples = {name: [] for name in names}
    with TemporaryDirectory(prefix="distill-batch-comparison-") as directory:
        root = Path(directory)
        input_path, artifact_path = root / "inputs.jsonl", root / "artifact.json"
        copyfile(inputs, input_path)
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
        receipt = {"version": 1, "scope": "cold CLI, exact file output parity on this input",
                   "artifact_sha256": artifact["sha256"], "input_sha256": _sha(input_path),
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
                "lower_median": ("tie" if medians["python"] == medians["rust"]
                                 else min(medians, key=medians.get))}, 0
