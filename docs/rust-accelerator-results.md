# Rust accelerator results

The verified Python and Rust batch paths produced byte-identical canonical
JSONL on Linux, macOS, and Windows. GitHub Actions ran the parity suite on Python 3.11 and 3.15 on each platform.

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
| macOS arm64 | 64,773 | 216,604 | 3.34× | 185,922 | 265,577 |
| Windows x64 | 66,800 | 236,046 | 3.53× | 170,357 | 126,769 |

## Mixed JSONL

Median records per second, including 698 expected refusals per 32,768
records in each round. Both engine paths published the same complete
file and returned exit code 3.

| Runner | Python engine | Rust engine | Rust speedup |
| --- | ---: | ---: | ---: |
| Linux x64 | 46,943 | 233,795 | 4.98× |
| macOS arm64 | 79,925 | 253,322 | 3.17× |
| Windows x64 | 68,300 | 203,816 | 2.98× |

## Method and scope

The harness launches each command in a fresh subprocess, rotates arm
order, and records seven wall-clock samples after one warmup per arm.
Times include startup, reading from a file, and writing and publishing an
atomic output file. The harness checks bytes and exit codes outside the
timed interval. Each runner uses a shared OS file cache. The direct
controls use the same output schema and file publication helper. In these
original hosted results, the direct controls ran on valid inputs only.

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
- [macOS arm64 raw timings](../results/runtime/rust-batch-macos-7d598df.json)
- [Windows x64 raw timings](../results/runtime/rust-batch-windows-7d598df.json)
- [Supplemental local macOS arm64 raw timings](../results/runtime/rust-batch-macos-local-7d598df.json)

## Direct controls on mixed inputs

A follow-up on macOS arm64, Python 3.15.2, and Rust 1.100.0 compared both
engines with two direct implementations on valid and mixed inputs. The
direct controls normalize strings themselves and use the shared decoder
and refusal contract for rows they cannot handle on the fast path. This
preserves the same atomic output, exit code, and ordered refusals. All four
arms matched the independently constructed output bytes on every round,
including 698 expected refusals per mixed batch of 32,768 rows.

| Input | Python engine p95 | Rust engine p95 | Direct stdlib p95 | Direct `orjson` p95 |
| --- | ---: | ---: | ---: | ---: |
| Mixed JSONL | 367.550 ms | 160.799 ms | 176.939 ms | 157.949 ms |
| Valid JSONL | 358.305 ms | 161.555 ms | 175.108 ms | 150.588 ms |

The Rust path cut mixed-batch p95 by 56% versus the Python engine on this
host. Direct `orjson` had the lowest observed p95 on both inputs.
[Raw follow-up timings](../results/runtime/rust-batch-mixed-controls-macos-arm64.json)

The hosted runs replayed the same inputs and expected output bytes on
Python 3.15.2 with Rust 1.99.1. The mixed-batch p95 results were:

| Runner | Python engine | Rust engine | Direct stdlib | Direct `orjson` |
| --- | ---: | ---: | ---: | ---: |
| Linux x64 | 380.041 ms | 118.440 ms | 150.116 ms | 121.463 ms |
| Windows x64 | 541.718 ms | 221.560 ms | 264.828 ms | 224.491 ms |
| macOS arm64 | 405.819 ms | 152.439 ms | 160.672 ms | 139.879 ms |

Rust had the lowest observed mixed-batch p95 on Linux and Windows, and
direct `orjson` led on macOS. Treat Rust as a way to accelerate an existing
Distill workflow when the shape is eligible. For a fixed line-normalization
job, include direct code in the comparison before choosing. These runs
measure elapsed time and behavior parity on generated fixtures. Fully
loaded costs and independent workload evidence remain open.
[Hosted run](https://github.com/rudycelekli/distill-anything/actions/runs/46748332991)
· [Linux samples](../results/runtime/rust-batch-mixed-controls-hosted-linux-x64.json)
· [Windows samples](../results/runtime/rust-batch-mixed-controls-hosted-windows-x64.json)
· [macOS samples](../results/runtime/rust-batch-mixed-controls-hosted-macos-arm64.json)

Replay with a fresh wheel, the [locked worker build](rust-accelerator.md),
and `orjson==3.13.0`. The follow-up uses 21 rounds per arm after warmup.
Its p95 is the nearest rank across full subprocess invocations, including
startup and atomic file output.

```sh
python -m examples.rust_batch_benchmark rust-batch-mixed-controls.json \
  --installed --with-orjson --rounds 21 \
  --rust-binary native/line-normalization/target/release/distill-jsonl-worker
```
