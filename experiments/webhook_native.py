"""Evaluate a conservative native JSON extractor without changing the runtime."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from time import perf_counter_ns
from statistics import median

from distillanything.codec import load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.unicode_nfc import beacon
from experiments.webhook_baselines import fused_fixed_path, strict_fixed_path
from experiments.webhook_benchmark import (
    DEV_ARCHIVE, DEV_COUNT, DEV_SEED, HOLDOUT_ARCHIVE, HOLDOUT_COUNT, WORKFLOW,
    _edge_checks, _host, _metadata, _percentile95, _sample_exact,
)

ARCHIVE = "2025-06-02-14.json.gz"
ROUNDS = 7
COUNT = 256
FRAME_BYTES = 1_048_576
ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "experiments/webhook_native.py",
    "experiments/native-webhook/Cargo.toml",
    "experiments/native-webhook/Cargo.lock",
    "experiments/native-webhook/src/main.rs",
)


def identities():
    return {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


class Worker:
    def __init__(self, binary, fallback):
        path = str(binary.resolve(strict=True))
        start = perf_counter_ns()
        version = subprocess.run([path, "--protocol-version"], capture_output=True, check=True, timeout=5)
        if version.stdout != b"distill-webhook-v1\n" or version.stderr:
            raise ValueError("unexpected native webhook worker protocol")
        self.process = subprocess.Popen([path, "--framed"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        self.setup_ns = perf_counter_ns() - start
        self.fallback = fallback

    def frame(self, texts, payload):
        self.process.stdin.write(len(payload).to_bytes(4, "big"))
        self.process.stdin.write(payload)
        self.process.stdin.flush()
        outcomes = []
        deferred = 0
        for text in texts:
            result = self.process.stdout.readline(400_000)
            if result == b"\n":
                outcomes.append(self.fallback(text))
                deferred += 1
                continue
            if not result.startswith(b'"') or not result.endswith(b'"\n'):
                raise ValueError("native worker returned a malformed row")
            value = json.loads(result)
            if type(value) is not str:
                raise ValueError("native worker returned a non-text result")
            outcomes.append(Outcome("ok", value))
        return outcomes, deferred

    def batch(self, texts):
        outcomes, group, payload = [], [], bytearray()
        deferred = 0
        for text in texts:
            wire = text.encode("utf-8") + b"\n"
            if b"\n" in wire[:-1] or len(wire) > FRAME_BYTES:
                raise ValueError("benchmark worker expects bounded single physical records")
            if len(payload) + len(wire) > FRAME_BYTES:
                results, count = self.frame(group, payload)
                outcomes.extend(results)
                deferred += count
                group, payload = [], bytearray()
            group.append(text)
            payload.extend(wire)
        if group:
            results, count = self.frame(group, payload)
            outcomes.extend(results)
            deferred += count
        return outcomes, deferred

    def close(self, clean):
        try:
            if clean:
                self.process.stdin.write(bytes(4))
                self.process.stdin.close()
                if self.process.wait(timeout=5) or self.process.stdout.read(1):
                    raise ValueError("native worker did not terminate cleanly")
        finally:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()


def _excluded(directory):
    previous = load(ROOT / "results/webhook/holdout.json")
    followup = load(ROOT / "results/webhook/codec-holdout.json")
    dev = _sample_exact(DEV_COUNT, directory / DEV_ARCHIVE, DEV_SEED)
    excluded = {case.repo for case in dev.cases}
    for report, count, filename in ((previous, HOLDOUT_COUNT, HOLDOUT_ARCHIVE),
                                     (followup, 256, "2025-05-05-14.json.gz")):
        selection = _sample_exact(count, directory / filename, report["beacon"]["randomness"], exclude=excluded)
        if _metadata(selection) != report["holdout"]:
            raise ValueError("a previous sample differs from its published commitment")
        excluded.update(case.repo for case in selection.cases)
    return excluded


def _measure(cases, worker, controls):
    inputs = [case.raw for case in cases]
    expected = [Outcome("ok", case.expected) for case in cases]
    batches = {name: lambda texts, call=call: ([call(text) for text in texts], 0)
               for name, call in controls.items()}
    batches["native_with_fallback"] = worker.batch
    names = tuple(batches)
    arms = {name: {"batch_ns": [], "row_ns": [], "deferrals": []} for name in names}
    for round_number in range(ROUNDS + 1):
        offset = round_number % len(names)
        for name in names[offset:] + names[:offset]:
            batch = batches[name]
            start = perf_counter_ns()
            output, deferred = batch(inputs)
            elapsed = perf_counter_ns() - start
            if output != expected:
                raise ValueError(f"{name} differs from expected labels in batch round {round_number}")
            if round_number:
                arms[name]["batch_ns"].append(elapsed)
                arms[name]["deferrals"].append(deferred)
                times = []
                for raw, label in zip(inputs, expected, strict=True):
                    start = perf_counter_ns()
                    if name == "native_with_fallback":
                        outcomes, _ = batch((raw,))
                        result = outcomes[0]
                    else:
                        result = controls[name](raw)
                    times.append(perf_counter_ns() - start)
                    if result != label:
                        raise ValueError(f"{name} differs from expected labels in row round {round_number}")
                arms[name]["row_ns"].append(times)
    for metrics in arms.values():
        metrics["exact_cases"] = len(cases)
        metrics["median_batch_ns"] = median(metrics["batch_ns"])
        metrics["p95_per_case_median_ns"] = _percentile95(
            [median(row) for row in zip(*metrics["row_ns"], strict=True)]
        )
    return arms


def _mixed(cases, worker, controls):
    texts = [case.raw for case in cases]
    expected = [Outcome("ok", case.expected) for case in cases]
    for index in range(0, len(cases), 10):
        if index % 20:
            texts[index] = '{"payload":{"pull_request":{"base":{"ref":"  \\u0130  "}}}}'
            expected[index] = Outcome("ok", "i\u0307")
        else:
            texts[index] = '{"payload":{"pull_request":{"base":{"ref":"main"}}},"noise":{"x":1,"x":2}}'
            expected[index] = Outcome("inconclusive", reason="invalid JSON", fallback=True)
    arms = {name: {"batch_ns": [], "deferrals": []} for name in (*controls, "native_with_fallback")}
    names = tuple(arms)
    for repeat in range(ROUNDS + 1):
        offset = repeat % len(names)
        for name in names[offset:] + names[:offset]:
            start = perf_counter_ns()
            if name == "native_with_fallback":
                output, deferred = worker.batch(texts)
            else:
                direct = controls[name]
                output, deferred = [direct(text) for text in texts], 0
            elapsed = perf_counter_ns() - start
            if output != expected:
                raise ValueError(f"{name} differs from expected mixed-input outcomes")
            if repeat:
                arms[name]["batch_ns"].append(elapsed)
                arms[name]["deferrals"].append(deferred)
    for values in arms.values():
        values["median_batch_ns"] = median(values["batch_ns"])
    return {"cases": len(cases), "injected": len(range(0, len(cases), 10)), "arms": arms}


def run(directory, freeze, binary):
    if freeze["sources"] != identities():
        raise ValueError("source differs from the frozen native experiment")
    compiled = prepare_artifact(compile_workflow(parse(WORKFLOW)))
    controls = {"compiled_python": compiled, "frozen_direct": fused_fixed_path,
                "direct_shared_codec": strict_fixed_path}
    excluded = _excluded(directory)
    pulse = beacon(freeze["round"])
    selected = _sample_exact(COUNT, directory / ARCHIVE, pulse["randomness"], exclude=excluded)
    worker = Worker(binary, compiled)
    clean = False
    try:
        checks = _edge_checks({**controls, "native_with_fallback": lambda text: worker.batch((text,))[0][0]})
        metrics = _measure(selected.cases, worker, controls)
        mixed = _mixed(selected.cases, worker, controls)
        clean = True
    finally:
        worker.close(clean)
    return {"version": 1, "host": _host(), "rounds": ROUNDS, "archive": ARCHIVE,
            "holdout": _metadata(selected), "beacon": pulse, "prior_clusters_excluded": len(excluded),
            "contract_cases": checks, "native_setup_ns": worker.setup_ns,
            "worker_sha256": sha256(binary.read_bytes()).hexdigest(), "arms": metrics,
            "mixed_diagnostic": mixed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("freeze", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory, load(args.freeze), args.binary))
