# Rust accelerator results

The verified Python and Rust batch paths produced byte-identical canonical
JSONL on Linux, macOS, and Windows. GitHub Actions passed the parity suite on Linux and Windows. macOS arm64 passed in local clean-wheel tests while the hosted macOS jobs remained queued. All three platforms were tested with Python 3.11 and 3.15.

The parity suite exercised Unicode whitespace and
escaping, malformed JSON and UTF-8, size limits, refusal recovery, stdout
streaming, and failure before atomic publication. The benchmark used
Python 3.15 and the installed wheel.
[Hosted verification and preview artifacts](https://github.com/rudycelekli/distill-anything/actions/runs/46573640457)

## Valid JSONL

Median records per second, 32,768 accepted records per round.

| Runner | Python engine | Rust engine | Rust speedup | Direct stdlib | Direct `orjson` |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linux x64 | 64,420 | 340,612 | 5.29× | 192,518 | 300,035 |
| macOS arm64 (local) | 79,818 | 190,765 | 2.39× | 175,750 | 218,878 |
| Windows x64 | 66,800 | 236,046 | 3.53× | 170,357 | 126,769 |

## Mixed JSONL

Median records per second, including 698 expected refusals per 32,768
records in each round. Both engine paths published the same complete
file and returned exit code 3.

| Runner | Python engine | Rust engine | Rust speedup |
| --- | ---: | ---: | ---: |
| Linux x64 | 46,943 | 233,795 | 4.98× |
| macOS arm64 (local) | 75,109 | 168,171 | 2.24× |
| Windows x64 | 68,300 | 203,816 | 2.98× |

## Method and scope

The harness launches each command in a fresh subprocess, rotates arm
order, and records seven wall-clock samples after one warmup per arm.
Times include startup, reading from a file, and writing and publishing an
atomic output file. The harness checks bytes and exit codes outside the
timed interval. Each runner uses a shared OS file cache. The direct
controls use the same output schema and file publication helper. They
implement this transformation directly and were measured on valid inputs
only.

The same eligible line normalization workflow runs in all comparisons.
The fixtures are generated and the results describe these particular
machines. The benchmark measures the file-backed path. Interactive
stdout uses one request per row and has different performance.

## Reproduce

Use commit `7d598df`, install the checkout wheel, build the worker using
the [setup guide](rust-accelerator.md), and run the benchmark from the
repository root. Install the optional direct control into the benchmark
environment. On Windows, add `.exe` to the worker path.

```sh
python -m pip install orjson==3.13.0
python -m examples.rust_batch_benchmark rust-batch-benchmark.json --installed --with-orjson \
  --rust-binary native/line-normalization/target/release/distill-jsonl-worker
```

- [Linux x64 raw timings](../results/runtime/rust-batch-linux-7d598df.json)
- [macOS arm64 (local) raw timings](../results/runtime/rust-batch-macos-local-7d598df.json)
- [Windows x64 raw timings](../results/runtime/rust-batch-windows-7d598df.json)
