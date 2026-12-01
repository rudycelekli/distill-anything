"""Time the optional Rust and default Python batch CLI with byte parity checks."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from math import ceil
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from distillanything.batch import _bounded_result, _evaluate, _input_lines
from distillanything.codec import encode, new_output, write_new
from distillanything.compiler import compile_workflow
from distillanything.runtime import Outcome, check_input
from examples.runtime_benchmark import _text_workflow


def _normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _direct_outcome(text):
    return Outcome("ok", _normalize(text))


def _control(source, target, mode):
    if mode == "orjson":
        import orjson

        parse_record = orjson.loads
    else:
        def parse_record(raw):
            return json.loads(raw.decode("utf-8"))
    quote = json.encoder.encode_basestring_ascii
    refused = 0
    with source.open("rb") as stream, new_output(target) as output:
        for index, raw in enumerate(_input_lines(stream), 1):
            # Only strings can succeed. Use the shared contract for every refused shape.
            if raw is not None and raw.lstrip(b" \t\r\n").startswith(b'"'):
                try:
                    text = parse_record(raw)
                    check_input(text)
                except ValueError:
                    pass
                else:
                    row = (f'{{"fallback":false,"line":{index},"reason":null,"status":"ok","value":'
                           f'{quote(_normalize(text))}}}\n')
                    output.write(row.encode("ascii"))
                    continue
            data, outcome = _bounded_result(index, _evaluate(raw, _direct_outcome))
            output.write(data)
            refused += outcome.status != "ok"
    return 3 if refused else 0


def _fixtures(count, mixed):
    invalid_wire = b'"\xff"\n'
    invalid_json = "expected a UTF-8 JSON string"
    invalid_input = "input must be UTF-8 text within the byte budget"
    invalid_rows = ((invalid_wire, invalid_json), (b'{"duplicate":1,"duplicate":2}\n', invalid_json),
                    (b"null\n", invalid_input), (b'"\\ud800"\n', invalid_input),
                    (b"\n", invalid_json))
    inputs, expected = bytearray(), bytearray()
    refused = 0
    for index in range(count):
        if mixed and index % 47 == 0:
            raw, reason = invalid_rows[(index // 47) % len(invalid_rows)]
            value = None
            refused += 1
        else:
            endings = ("\r\n", "\r", "\n")
            padding = ("\x1c", "\u3000", "\x85", " ")
            pad = padding[index % len(padding)]
            head = f"record {index:07d} résumé 東京"
            tail = "é\x7f\u200b😀"
            value = f"{head}\n{tail}"
            text = f"{pad}{head}{endings[index % len(endings)]}{tail}{pad}\r\n"
            raw = json.dumps(text, ensure_ascii=index % 2 == 0).encode("utf-8")
            raw += b"\r\n" if index % 17 == 0 else b"\n"
            reason = None
        inputs.extend(raw)
        expected.extend(encode({"fallback": False, "line": index + 1, "reason": reason,
                                "status": "ok" if reason is None else "inconclusive", "value": value}))
        expected.append(10)
    return bytes(inputs), bytes(expected), refused


def _run(command, output, wanted, expected):
    start = perf_counter_ns()
    process = subprocess.run(command, capture_output=True, timeout=60)
    elapsed = perf_counter_ns() - start
    if process.returncode != wanted or process.stdout or process.stderr:
        raise ValueError(f"unexpected process result: {process.returncode}, "
                         f"stdout={process.stdout[:500]!r}, stderr={process.stderr[:500]!r}")
    if output.read_bytes() != expected:
        raise ValueError(f"{output.name}: output differs from the expected canonical JSONL bytes")
    output.unlink()
    return elapsed


def benchmark(binary, *, count=32_768, rounds=7, with_orjson=False, installed=False, reference_binary=None):
    binary = binary.resolve(strict=True)
    if reference_binary is not None:
        reference_binary = reference_binary.resolve(strict=True)
    artifact = compile_workflow(_text_workflow())
    environment = {"python": platform.python_version(), "machine": platform.machine(), "system": platform.system(),
                   "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip()}
    if with_orjson:
        environment["orjson"] = version("orjson")
    suites = {}
    cli = [sys.executable, *(["-I"] if installed else []), "-m", "distillanything", "run-batch"]
    control = [sys.executable, "-m", "examples.rust_batch_benchmark", "--control"]
    with TemporaryDirectory(prefix="distill-rust-bench-") as directory:
        root = Path(directory)
        artifact_path = root / "artifact.json"
        write_new(artifact_path, artifact)
        for suite, mixed in (("valid", False), ("mixed", True)):
            payload, expected, refused = _fixtures(count, mixed)
            source = root / f"{suite}.jsonl"
            source.write_bytes(payload)
            commands = {}
            outputs = {}
            for name in ("python", "rust"):
                outputs[name] = root / f"{name}.jsonl"
                commands[name] = [*cli, str(artifact_path), str(source), "-o", str(outputs[name])]
            commands["rust"] += ["--rust-binary", str(binary)]
            if reference_binary is not None:
                outputs["rust_reference"] = root / "rust_reference.jsonl"
                commands["rust_reference"] = [*cli, str(artifact_path), str(source), "-o",
                                              str(outputs["rust_reference"]), "--rust-binary", str(reference_binary)]
            for mode in ("stdlib", "orjson") if with_orjson else ("stdlib",):
                name = f"direct_{mode}"
                outputs[name] = root / f"{name}.jsonl"
                commands[name] = [*control, mode, str(source), str(outputs[name])]
            samples = {name: [] for name in commands}
            order = tuple(commands)
            for round_number in range(rounds + 1):
                first = round_number % len(order)
                for name in order[first:] + order[:first]:
                    elapsed = _run(commands[name], outputs[name], 3 if refused else 0, expected)
                    if round_number:
                        samples[name].append(elapsed)
            suites[suite] = {
                "attempts_per_round": count, "accepted_per_round": count - refused, "refused_per_round": refused,
                "input_bytes": len(payload), "input_sha256": sha256(payload).hexdigest(),
                "canonical_output_sha256": sha256(expected).hexdigest(),
                "arms": {name: {"wall_ns": durations, "p95_wall_ns": sorted(durations)[ceil(.95 * len(durations)) - 1],
                                "median_records_per_second": count * 1e9 / median(durations)}
                         for name, durations in samples.items()},
            }
    return {
        "version": 1, "method": "fresh subprocess wall time, atomic file output, byte-for-byte validation",
        "scope": "one eligible workflow on generated valid and mixed JSONL fixtures",
        "rounds": rounds, "artifact_sha256": artifact["sha256"], "environment": environment,
        "rust_binary_sha256": sha256(binary.read_bytes()).hexdigest(),
        **({"rust_reference_sha256": sha256(reference_binary.read_bytes()).hexdigest()}
           if reference_binary is not None else {}),
        "harness_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "installed_cli": installed, "suites": suites,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--rust-binary", type=Path)
    parser.add_argument("--reference-rust-binary", type=Path, help="include a second worker in the paired run")
    parser.add_argument("--cases", type=int, default=32_768)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--with-orjson", action="store_true")
    parser.add_argument("--installed", action="store_true", help="execute distill using its installed wheel")
    parser.add_argument("--control", nargs=3, metavar=("MODE", "INPUT", "OUTPUT"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.control:
        mode, source, target = args.control
        if mode not in ("stdlib", "orjson"):
            parser.error("unknown direct control")
        return _control(Path(source), Path(target), mode)
    if not args.rust_binary or not args.output:
        parser.error("expected an output path and --rust-binary")
    if not 100 <= args.cases <= 100_000 or not 3 <= args.rounds <= 25:
        parser.error("--cases must be 100–100000 and --rounds must be 3–25")
    report = benchmark(args.rust_binary, count=args.cases, rounds=args.rounds,
                       with_orjson=args.with_orjson, installed=args.installed,
                       reference_binary=args.reference_rust_binary)
    write_new(args.output, report)
    print(args.output)


if __name__ == "__main__":
    raise SystemExit(main())
