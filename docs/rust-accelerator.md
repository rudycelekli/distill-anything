# Try the optional Rust JSONL accelerator

The Rust worker handles a verified workflow whose compiled graph is a
single `string_steps` output node that applies `line_endings` and then
`strip` to the input. It normalizes line endings and trims whitespace using
Python's rules. The Python CLI owns artifact verification, the batch input
contract, refusal reasons, and atomic output publication.

## Download the preview

The [hosted verification run](https://github.com/rudycelekli/distill-anything/actions/runs/46573640457)
has preview artifacts for Linux x64, macOS arm64, and Windows x64. Each artifact
contains the wheel, worker, source commit, and SHA-256 checksums. GitHub
requires sign-in for artifact downloads. Verify the hashes, install the
downloaded wheel in a fresh environment, and use the downloaded worker path
in the comparison commands below. On Linux and macOS, make the extracted
worker executable with `chmod +x`. For another architecture, build from
source.

## Build and compare locally

Use a Git checkout, Python 3.11 or newer, and a stable Rust toolchain with
Cargo. Run the commands from the repository root in a fresh Python environment.

```sh
python -m pip install .
cargo build --locked --release --manifest-path native/line-normalization/Cargo.toml

distill-workflows compile examples/workflows/normalize-lines.workflow.json -o normalization.artifact.json
distill-workflows run-batch normalization.artifact.json examples/workflows/normalize-lines.input.jsonl -o python-results.jsonl
distill-workflows run-batch normalization.artifact.json examples/workflows/normalize-lines.input.jsonl -o rust-results.jsonl --rust-binary native/line-normalization/target/release/distill-jsonl-worker
python -c "from pathlib import Path; assert Path('python-results.jsonl').read_bytes() == Path('rust-results.jsonl').read_bytes(); print('Identical output')"
```

On Windows, use `native/line-normalization/target/release/distill-jsonl-worker.exe`
for the binary. Every `-o` path must be new. Use a trusted worker executable
from your own build. The CLI launches exactly the supplied path after
checking the artifact and worker protocol.

## What it preserves

- Canonical ASCII JSONL output, including escaped Unicode and line numbers.
- Per-record refusals and continued processing. Python classifies any input
  the worker defers, including malformed JSON and records over the limit.
- Input from a file or stdin. With stdout, the CLI publishes each row before
  reading the next one. With `-o`, it batches work and atomically publishes
  the complete result file, including rows refused with exit code 3.
- The original Python path remains the default for every workflow. The Rust
  option rejects unsupported artifacts and an incompatible worker with exit
  code 2. Use Python on other workflow shapes.

Start performance comparisons with `-o`. Interactive stdout exchanges
one row at a time to preserve streaming latency.
For a fixed line-normalization job, include the direct `orjson` control.
It had the lowest batch p95 in the mixed-input macOS follow-up.
[Benchmark results and raw samples](rust-accelerator-results.md)

Trying the preview on a workflow of your own? Share what worked and where
you got stuck in the [five-developer trial](https://github.com/rudycelekli/distill-anything/issues/1).

## Compare backends on your file

With the checkout CLI and the same worker, measure which backend is faster
for your actual JSONL file. The command snapshots the inputs and compares
the exit status and complete output bytes after each cold CLI run.

```sh
distill-workflows compare-batch normalization.artifact.json examples/workflows/normalize-lines.input.jsonl \
  --rust-binary native/line-normalization/target/release/distill-jsonl-worker -o comparison.json
```

The JSON receipt includes the source and output commitments, raw wall
times, and the backend with the lower observed median. A mismatch returns
exit code 4 and records the differing hashes without choosing a timing
winner. This checks parity with the Python runtime on the supplied file.
Independent labels and cost evidence are required for qualification.
[Qualification](qualification.md)

On one macOS arm64 development run, the three-row sample was nearly tied.
Repeating the same sample to 32,769 rows gave median cold CLI times of
607 ms for Python and 232 ms for Rust. Both comparisons matched every
output byte. [Three-row receipt](../results/runtime/compare-batch-small.json)
· [32,769-row receipt](../results/runtime/compare-batch-large.json)

## Replay a batch receipt

Send the matching receipt, compiled artifact, JSONL file, and exact worker
binary through a trusted channel. A build from the same source may have a
different binary SHA-256. If the artifact requires a trace, include the
matching trace.

```sh
distill-workflows verify-batch-receipt comparison.json normalization.artifact.json \
  examples/workflows/normalize-lines.input.jsonl \
  --rust-binary native/line-normalization/target/release/distill-jsonl-worker \
  -o verification.json
```

The verifier checks the receipt's timing arithmetic and the artifact, input,
and worker identities before replay. It runs both backends once, checks
their full output bytes and exit codes, and compares the output digest,
exit code, and record count with the original receipt. Pass
`--receipt-sha256` with an independently shared canonical digest to check
the receipt itself. A replay mismatch returns 4. Invalid data or mismatched
input identities return 2.

Verification establishes output reproduction and internal consistency.
Historical timings are observations from the original machine. Use
`compare-batch` to measure speed on another host.
[Three-row replay verification](../results/runtime/compare-batch-small-verification.json)
· [32,769-row replay verification](../results/runtime/compare-batch-large-verification.json)
