"""Measure prepared execution and JSONL throughput against direct controls."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns

import distillanything
from distillanything.batch import stream_batch
from distillanything.codec import Invalid, decode, digest, encode, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome, check_input


@dataclass(frozen=True)
class Case:
    text: str
    value: str | None


WORKFLOW_DIR = Path(__file__).resolve().parent / "workflows"
ARMS = ("compiled", "direct")


def _direct_ticket(text):
    try:
        check_input(text)
        record = decode(text)
        if type(record) is not dict:
            raise Invalid("JSON object required")
        try:
            raw = record["payload"]["tickets"][0]["priority"]
        except (TypeError, KeyError, IndexError) as exc:
            raise Invalid("JSON Pointer does not resolve") from exc
        if type(raw) is not str:
            raise Invalid("JSON Pointer must resolve to text")
        return Outcome("ok", raw.strip().lower())
    except Invalid as exc:
        return Outcome("inconclusive", reason=str(exc))


def _direct_text(text):
    try:
        check_input(text)
    except Invalid as exc:
        return Outcome("inconclusive", reason=str(exc))
    return Outcome("ok", text.replace("\r\n", "\n").replace("\r", "\n").strip())


def _ticket_cases(count):
    for i in range(count):
        priority = ("high", "normal", "low", "élevé")[i % 4]
        if i % 31 == 0:
            yield Case('{"payload":{"tickets":[]}}', None)
        elif i % 31 == 1:
            yield Case('{"payload":{"tickets":[{"priority":7}]}}', None)
        elif i % 31 == 2:
            yield Case('{"payload":{"tickets":[{"priority":', None)
        else:
            padding = (" ", "\t", "\u00a0")[i % 3]
            ticket = {"priority": f"{padding}{priority.upper()}{padding}", "request": f"TK-{i:07d}"}
            yield Case(json.dumps({"payload": {"tickets": [ticket]}}, ensure_ascii=False), priority)


def _text_cases(count):
    endings = ("\r\n", "\r", "\n")
    for i in range(count):
        label = f"Record {i:07d}\n  résumé 東京"
        yield Case("\t" + label.replace("\n", endings[i % 3]) + "\r\n", label)


def _text_workflow():
    return parse({"version": 1, "name": "line_normalization", "permissions": [], "fallback": "none",
                  "output": "clean", "nodes": [
                      {"id": "clean", "op": "string_steps", "args": ["input"],
                       "config": ["line_endings", "strip"], "observed": False}]})


def _check(status, value, expected):
    if (status, value) != (("ok", expected) if expected is not None else ("inconclusive", None)):
        raise ValueError("benchmark outcome does not match its fixture label")


def _check_outcomes(cases, outcomes):
    for case, result in zip(cases, outcomes, strict=True):
        _check(result.status, result.value, case.value)


def _check_stream(cases, raw):
    for line, (case, record) in enumerate(zip(cases, raw.splitlines(), strict=True), 1):
        row = json.loads(record)
        if row["line"] != line:
            raise ValueError("benchmark batch changed input order")
        _check(row["status"], row["value"], case.value)


def _measure(cases, artifact, direct, rounds):
    compiled = prepare_artifact(artifact)
    runners = {"compiled": compiled, "direct": direct}
    warm = {name: [] for name in ARMS}
    batch = {name: [] for name in ARMS}
    wire = b"".join(encode(case.text) + b"\n" for case in cases)
    expected_refusals = sum(case.value is None for case in cases)
    # Validate both execution arms outside timing and prewarm both paths.
    fallbacks = {}
    for name, runner in runners.items():
        outcomes = [runner(case.text) for case in cases]
        _check_outcomes(cases, outcomes)
        fallbacks[name] = sum(outcome.fallback for outcome in outcomes)
        stream_batch(BytesIO(wire), BytesIO(), runner)
    for round_number in range(rounds):
        for name in ARMS if round_number % 2 == 0 else ARMS[::-1]:
            runner = runners[name]
            start = perf_counter_ns()
            outcomes = [runner(case.text) for case in cases]
            warm[name].append(perf_counter_ns() - start)
            _check_outcomes(cases, outcomes)
            reader, writer = BytesIO(wire), BytesIO()
            start = perf_counter_ns()
            refused = stream_batch(reader, writer, runner)
            batch[name].append(perf_counter_ns() - start)
            if refused != expected_refusals:
                raise ValueError("benchmark refusal count differs from the expected labels")
            _check_stream(cases, writer.getvalue())

    def summarize(blocks):
        return {name: {"sample_ns": samples, "median_ns_per_record": median(samples) / len(cases),
                       "median_records_per_second": len(cases) * 1_000_000_000 / median(samples)}
                for name, samples in blocks.items()}

    return {"attempts_per_round": len(cases), "accepted_per_round": len(cases) - expected_refusals,
            "refused_per_round": expected_refusals, "fallbacks_per_round": fallbacks, "wire_bytes": len(wire),
            "case_commitment": digest([[case.text, case.value] for case in cases]),
            "artifact_sha256": artifact["sha256"], "warm": summarize(warm), "jsonl": summarize(batch)}


def benchmark(count, rounds):
    if type(count) is not int or not 100 <= count <= 50_000:
        raise Invalid("cases must be in the range 100–50000")
    if type(rounds) is not int or not 3 <= rounds <= 25:
        raise Invalid("rounds must be in the range 3–25")
    source = {"benchmark": sha256(Path(__file__).read_bytes()).hexdigest()}
    engine = Path(distillanything.__file__).parent
    for name in ("batch.py", "codec.py", "compiler.py", "ir.py", "runtime.py"):
        source[name] = sha256((engine / name).read_bytes()).hexdigest()
    suites = (
        ("nested_ticket", _ticket_cases, parse(load(WORKFLOW_DIR / "ticket-webhook.workflow.json")), _direct_ticket),
        ("line_normalization", _text_cases, _text_workflow(), _direct_text),
    )
    return {"version": 1, "method": "alternating paired warm runtime and buffered JSONL v1",
            "scope": "synthetic generated fixtures; in-process wall time; no startup, network, or cost",
            "rounds": rounds, "host": {"system": platform.system(), "machine": platform.machine(),
                                      "python": platform.python_version()},
            "source_sha256": source,
            "suites": {name: _measure(list(cases(count)), compile_workflow(workflow), direct, rounds)
                       for name, cases, workflow, direct in suites}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON report path")
    parser.add_argument("--cases", type=int, default=4096)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    try:
        result = benchmark(args.cases, args.rounds)
        write_new(args.output, result)
    except (Invalid, OSError) as exc:
        parser.error(str(exc))
    print(args.output)


if __name__ == "__main__":
    main()
