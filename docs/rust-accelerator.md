# Try the optional Rust JSONL accelerator

The Rust worker handles a verified workflow whose compiled graph is a
single `string_steps` output node that applies `line_endings` and then
`strip` to the input. It normalizes line endings and trims whitespace using
Python's rules. The Python CLI owns artifact verification, the batch input
contract, refusal reasons, and atomic output publication.

## Download the preview

The [hosted verification run](https://github.com/rudycelekli/distill-anything/actions/runs/46573640457)
has preview artifacts for Linux x64 and Windows x64. The macOS arm64
artifact will appear there after its hosted job completes. The source
build below is available on macOS now. Each artifact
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
[Benchmark results and raw samples](rust-accelerator-results.md)

Trying the preview on a workflow of your own? Share what worked and where
you got stuck in the [five-developer trial](https://github.com/rudycelekli/distill-anything/issues/1).
