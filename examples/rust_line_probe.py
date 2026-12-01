"""Compare a Rust normalization probe with two direct Python JSONL controls."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter_ns

from examples.runtime_benchmark import _direct_text, _text_cases
from distillanything.batch import stream_batch
from distillanything.codec import write_new


def _standalone_python(use_orjson=False):
    if use_orjson:
        import orjson
        load_record = orjson.loads
        encode_record = orjson.dumps
    else:
        load_record = json.loads
        encode_record = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode

    for index, record in enumerate(sys.stdin.buffer, 1):
        text = load_record(record)
        value = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        row = {"fallback": False, "line": index, "reason": None, "status": "ok", "value": value}
        encoded = encode_record(row)
        if not use_orjson:
            encoded = encoded.encode("utf-8")
        sys.stdout.buffer.write(encoded + b"\n")


def benchmark(rust_binary, *, with_orjson=False, cases=32_768, rounds=9):
    fixtures = list(_text_cases(cases - 1))
    fixture_rows = [(case.text, case.value) for case in fixtures]
    fixture_rows.append(("\x1c\x85\ufefftest\u3000\r\n\x1f", "\ufefftest"))
    source = "".join(json.dumps(text, ensure_ascii=False) + "\n" for text, _ in fixture_rows).encode()
    commands = {
        "rust": [str(rust_binary.resolve())],
        "direct_python": [sys.executable, "-m", "examples.rust_line_probe", "--worker", "direct_python"],
        "engine_jsonl_direct_python": [
            sys.executable, "-m", "examples.rust_line_probe", "--worker", "engine_jsonl_direct_python",
        ],
    }
    if with_orjson:
        commands["python_orjson"] = [sys.executable, "-m", "examples.rust_line_probe", "--worker", "python_orjson"]
    runtime = {"rust": subprocess.check_output(["rustc", "--version"], text=True).strip(),
               "python": platform.python_version(), "system": platform.system(), "machine": platform.machine()}
    if with_orjson:
        runtime["orjson"] = version("orjson")
    samples = {name: [] for name in commands}
    order = tuple(commands)
    for round_index in range(rounds + 1):
        first = round_index % len(order)
        for name in order[first:] + order[:first]:
            start = perf_counter_ns()
            result = subprocess.run(commands[name], input=source, stdout=subprocess.PIPE, check=True)
            elapsed = perf_counter_ns() - start
            for index, (payload, (_, expected)) in enumerate(zip(result.stdout.splitlines(), fixture_rows, strict=True), 1):
                row = {"fallback": False, "line": index, "reason": None, "status": "ok", "value": expected}
                if json.loads(payload) != row:
                    raise ValueError(f"{name} differed from the fixture at row {index}")
            if round_index:
                samples[name].append(elapsed)
    return {"cases": cases, "rounds": rounds, "input_sha256": sha256(source).hexdigest(),
            "scope": "valid UTF-8 JSON strings; fresh processes and piped I/O; decoded result equality",
            "rust_binary_sha256": sha256(rust_binary.read_bytes()).hexdigest(),
            "runtime": runtime,
            "arms": {name: {"wall_ns": durations, "median_records_per_second": cases * 1e9 / median(durations)}
                     for name, durations in samples.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("direct_python", "engine_jsonl_direct_python", "python_orjson"))
    parser.add_argument("--with-orjson", action="store_true")
    parser.add_argument("--rust-binary", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker in ("direct_python", "python_orjson"):
        _standalone_python(args.worker == "python_orjson")
    elif args.worker:
        raise SystemExit(bool(stream_batch(sys.stdin.buffer, sys.stdout.buffer, _direct_text)))
    elif args.rust_binary and args.output:
        write_new(args.output, benchmark(args.rust_binary, with_orjson=args.with_orjson))
    else:
        parser.error("expected --rust-binary and --output")


if __name__ == "__main__":
    main()
