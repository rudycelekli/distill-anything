# Native nested JSON webhook experiment

The warm Rust worker with Python fallback matched all 256 holdout records
on all seven measured rounds. It processed the batch **2.34× as fast** as
the fastest direct Python batch control. Its primary single-record p95
was **2.12× as fast** as the fastest direct Python p95.
[Raw timings and commitments](../results/webhook/native-holdout.json)

| Implementation | Median batch time | p95 of per-case row medians | Mixed batch median |
| --- | ---: | ---: | ---: |
| Rust worker with Python fallback | 12.613 ms | 81.292 µs | 11.671 ms |
| Frozen direct Python control | 29.489 ms | 172.666 µs | 26.341 ms |
| Direct Python with the shared strict codec | 29.538 ms | 172.416 µs | 26.441 ms |
| Compiled Python workflow | 29.871 ms | 175.041 µs | 26.761 ms |

The worker deferred one authentic record and 27 mixed records per round.
The mixed run preserved all 13 duplicate-key refusals and all 243 supported
results. The worker version check and startup took 40.790 ms before the
warm comparison, so one-shot invocations can give a different result.
Timing used one macOS arm64 host with CPython 3.14.4. This run measures
wall time and output parity. Costs and deployment behavior remain outside
its scope.

This Rust prototype extracts and normalizes
`/payload/pull_request/base/ref` from a GitHub public pull-request event.
It validates the entire input before returning a value, including decoded
duplicate keys outside the selected path, UTF-8, JSON grammar, and depth
and byte limits. It accelerates ASCII branch names and delegates ambiguous
cases, including Unicode case conversion, to the existing Python workflow.
The production CLI continues to use its existing backends.

## Measurement

The candidate and runner were frozen before acquiring the new GH Archive
hour. The holdout uses 256 repositories and excludes all 896 repository
clusters selected in the prior three splits. A drand quicknet round after
the freeze selects the records. A separate BLS verification confirms
the published round. The public source records are GitHub Events API
objects. [Source and earlier holdouts](webhook-benchmark.md)
· [Freeze commit](https://github.com/rudycelekli/distill-anything/commit/d07823cc579bda84393f4fefd5348e0d03137f65)

The native batch measurement includes UTF-8 encoding, framed request and
response pipes, decoding the result, and any Python fallback. The worker
starts before timing and remains open. The isolated row p95 sends one
record per request and reports the nearest-rank 95th percentile of per-case
medians. The batch comparison uses seven timed rounds after warmup,
rotating arm order and checking all outputs against independently labeled
cases. No file or HTTP delivery time is included.

The mixed diagnostic replaces 26 held-out records with 13 duplicate-key
refusals and 13 supported Unicode branch values. These authored records
deliberately require Python fallback. The diagnostic measures the cost of
that mix separately from the authentic event sample.

## Reproduce

Use the freeze commit, the three [earlier archives](webhook-benchmark.md),
and the new source hour. Use the locked Rust build and Python 3.14 or newer
for a local replay. On Windows, add `.exe` to the worker filename.

```sh
curl -fSL https://data.gharchive.org/2025-06-02-14.json.gz -o artifacts/webhook/2025-06-02-14.json.gz
cargo build --locked --release --manifest-path experiments/native-webhook/Cargo.toml
python -m experiments.webhook_native artifacts/webhook \
  experiments/webhook-study/native-freeze.json \
  experiments/native-webhook/target/release/distill-webhook-worker \
  artifacts/webhook/native-replay.json
```

[Cross-platform parity checks](https://github.com/rudycelekli/distill-anything/actions/runs/46590316756)

## One batch per worker lifecycle

Direct Python had lower p95 at all four measured batch sizes on macOS
arm64 with CPython 3.14.4 and a locked Rust 1.99.1 release build. Use
direct Python for single-use batches in this measured range. The earlier
warm results describe a persistent worker. That path continues to warrant
evaluation for workloads that can reuse the process.
[Per-round measurements and source commitments](../results/webhook/native-cold-start.json)

| Records per invocation | Fastest measured direct Python p95 | Fresh Rust worker p95 |
| ---: | ---: | ---: |
| 1 | 0.218 ms | 50.255 ms |
| 32 | 4.015 ms | 58.909 ms |
| 128 | 16.722 ms | 65.407 ms |
| 256 | 31.732 ms | 68.009 ms |

Use the same source archives and worker build to replay the published
256-record holdout selection with the worker started and stopped for
every batch.

```sh
python -m experiments.webhook_cold_start artifacts/webhook \
  experiments/native-webhook/target/release/distill-webhook-worker \
  artifacts/webhook/native-cold-start.json
```

The replay measures 21 paired rounds at each batch size. It rotates the
execution order and compares against all three direct Python controls on
the same records. The table uses the lowest observed p95 among the
controls at each size. Worker time includes the protocol check, process launch,
request encoding, framing, fallback, and shutdown. The host Python
interpreter is already running in every arm, and OS process and file caches
can be warm. Inputs and labels are prepared before timing. Every outcome
is checked against its label after timing. The p95 is the nearest-rank
percentile across complete batch invocations. This replay measures
latency on the existing public data. A fully loaded cost comparison
requires attributable cost records.

## In-process PyO3 research wheel

The optional extension and subprocess worker share one parser module. On
128 public development records, their outputs and the direct Python
control matched on every timed round. All nine authored contract cases
passed. The published comparison ran on macOS arm64 with CPython 3.14.4.

| Backend | Median batch | p95 of per-case medians |
| --- | ---: | ---: |
| Direct Python | 15.907 ms | 186.000 µs |
| Rust subprocess with Python fallback | 6.898 ms | 91.458 µs |
| In-process Rust with Python fallback | 4.827 ms | 57.500 µs |

The in-process path reduced batch time by 30.0% and p95 by 37.1% against
the Rust worker. Timing is warm and describes the existing development
sample. The optional wheel built, installed, and passed the contract tests
on Linux, macOS, and Windows. Production qualification still needs fresh
holdout measurements. A native failure inside an extension shares the
Python process. The subprocess provides a separate process boundary.
[Raw development timings](../results/webhook/pyo3-development.json)
· [Hosted wheel checks](https://github.com/rudycelekli/distill-anything/actions/runs/46681648027)
· [Wheel build instructions](../experiments/native-webhook-py/README.md)

After building and installing the optional wheel and worker, replay the
development benchmark from the repository root.

```sh
python -m experiments.webhook_extension_probe artifacts/webhook \
  experiments/native-webhook/target/release/distill-webhook-worker \
  artifacts/webhook/extension-replay.json
```

### Fresh public extension holdout

The extension matched all 256 cases and all nine authored contract checks.
On macOS arm64 with CPython 3.14.4, it had **3.10× lower warm p95** and
**3.30× faster median batch time** than the fastest direct Python control.
The sampled extension calls took the native path. The contract checks
also exercised Python fallback and refusals.
[Full timing and selection receipts](../results/webhook/extension-holdout.json)

| Backend | Median batch | p95 of per-case medians |
| --- | ---: | ---: |
| Fastest direct Python control | 28.947 ms | 170.875 µs |
| Warm worker with Python fallback | 12.839 ms | 79.291 µs |
| In-process Rust with Python fallback | 8.761 ms | 55.084 µs |

The protocol fixed the runner, controls, source archive, and 256-case
selection size before the archive was acquired. The new selection excluded
the 1,152 repository clusters used by the earlier development and holdout
runs. A future drand round selected one labeled event per remaining sampled
repository. The BLS signature and the agreed relay values matched.
The benchmark compares the extension, persistent worker, and
three direct Python controls in seven timed rounds after warmup.
[Protocol freeze](https://github.com/rudycelekli/distill-anything/commit/01e1f6e3682b076cb6a0ba397c4258b48ac42c23)
· [Verified beacon](../results/webhook/extension-beacon.json)
· [GH Archive source](https://www.gharchive.org/)
· [drand protocol](https://docs.drand.love/docs/specification/)

The primary p95 is the nearest-rank percentile of per-record medians.
Every arm is checked against the expected label for each timed row and
batch. The extension timing includes UTF-8 encoding and Python fallback.
Python and extension imports happen before timing. The data consists of
public Events API records with independently derived labels. Private
operator acceptance and measured costs are open.

To rerun the frozen benchmark, use the protocol freeze commit linked
above. Its source commitments cover the runner and Python engine. Download
the new archive alongside the four older archives, then build and install
the extension wheel from that revision and use that Python environment.

```sh
curl -fSL https://data.gharchive.org/2025-07-07-14.json.gz -o artifacts/webhook/2025-07-07-14.json.gz
deno run --node-modules-dir=none --allow-net=api.drand.sh experiments/verify-beacon.mjs 34448054
python -m experiments.webhook_extension_holdout artifacts/webhook \
  experiments/webhook-study/extension-freeze.json \
  experiments/native-webhook/target/release/distill-webhook-worker \
  artifacts/webhook/extension-holdout-replay.json
```

### Fresh Python process replay

The extension had lower process-level p95 for batches of 128 and 256
records on the tested macOS arm64 host. Direct Python had lower observed
p95 at sizes 1 and 32. All outputs matched. The extension binary was
identical to the one used for the warm holdout.
[Per-invocation results](../results/webhook/extension-cold-start.json)

| Records per invocation | Lowest direct Python p95 | In-process Rust p95 |
| ---: | ---: | ---: |
| 1 | 92.370 ms | 97.056 ms |
| 32 | 94.308 ms | 98.353 ms |
| 128 | 114.429 ms | 105.737 ms |
| 256 | 154.645 ms | 144.329 ms |

Use the warm results when evaluating an already-running service. For
single-use jobs, process overhead reduced the observed benefit to 7–8%
at sizes 128 and 256. Measure a representative job on the deployment
host before changing backends.

This replay recovers the same 256-record selection using its published
commitment. Each round starts a fresh Python process for each of the
three direct controls and the Rust extension. All arms read identical
JSONL bytes from stdin and write identical structured outcomes to stdout.
Timing includes process launch, imports, stdin and stdout, and exit.
The extension also verifies and prepares its existing fallback artifact
inside the timed process. Generating that artifact and preparing the
input bytes happen before timing.

The p95 is the nearest-rank percentile across 21 complete invocations at
each size. Execution order rotates across arms. The filesystem and OS
can reuse caches across invocations.

```sh
python -m experiments.webhook_extension_cold artifacts/webhook \
  artifacts/webhook/extension-cold-replay.json
```

### CPU usage per accepted output

On the same macOS arm64 host and extension binary, warm CPU consumption
per accepted output fell about **69%** against the lowest-CPU direct
Python control in each mix. The benchmark checked every output and
refusal. [Raw paired usage measurements](../results/webhook/extension-cpu.json)

| Batch mix | Direct Python CPU per accepted output | Rust extension CPU per accepted output | CPU seconds saved per million accepted outputs |
| --- | ---: | ---: | ---: |
| 256 authentic events | 118.45 µs | 36.69 µs | 81.76 |
| 256 events including 26 injected cases | 112.30 µs | 34.98 µs | 77.32 |

The per-million column scales the observed difference at the same mix.
For billing that is proportional to CPU time, multiply the saved CPU
seconds by the attributable per-CPU-second rate to estimate the compute
savings available to offset additional operating costs. This estimate
depends on deployment utilization and billing terms.

The CPU replay measures process CPU time and batch wall time together.
It compares the in-process extension against all three direct Python
controls on the existing 256-case selection. A separate mix replaces
13 records with Unicode values and 13 with duplicate-key refusals.
The CPU numerator includes every timed attempt, including refusals.
The denominator counts complete outputs that match the expected value.
An output mismatch invalidates the measurement. Each arm runs 21 measured
rounds after warmup in a rotating execution order.

```sh
python -m experiments.webhook_extension_cpu artifacts/webhook \
  artifacts/webhook/extension-cpu-replay.json
```

This measures CPU consumption inside an already-running process.
Setup, imports, external verification, billing, and labor are outside
the timed work. Use actual billed quantities and approved rates for a
[fully loaded cost decision](cost-measurement.md).

### Multiple callers in one process

On macOS arm64 with GIL-enabled CPython 3.14.4, the extension had a lower median
batch time and lower per-call p95 than every direct Python control at
all four caller counts, in both workload mixes. Adding threads did not
consistently improve throughput. The lowest extension median was at
two callers on authentic events and one caller on the mixed sample.
[Raw timing and parity results](../results/webhook/extension-threads.json)

| Callers | Best direct batch median | Rust batch median | Best direct per-call p95 | Rust per-call p95 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 43.339 ms | 12.699 ms | 242.166 µs | 77.125 µs |
| 2 | 33.274 ms | 11.316 ms | 207.833 µs | 68.750 µs |
| 4 | 35.549 ms | 11.430 ms | 204.041 µs | 68.625 µs |
| 8 | 40.295 ms | 13.694 ms | 238.459 µs | 85.875 µs |

The table shows authentic events. At eight callers on the mixed sample,
the extension also had lower p95 than direct Python, at 90.250 µs versus
249.792 µs. Use these measurements to choose what to benchmark first on
a target host. Service limits and network-level latency remain open.

The thread-pool replay uses the same 256 labeled public events and the
same mixed fallback and refusal cases as the CPU replay. Each round
starts 1, 2, 4, or 8 shards together in a warm Python thread pool. The
direct Python controls and the in-process Rust extension receive
identical shards. Every response is checked against its expected outcome.

The batch clock includes submitting all shards and collecting their results.
Per-call p95 is the nearest-rank percentile of per-case medians and starts
when each call begins. It excludes time waiting behind earlier inputs in
the shard. Fifteen measured rounds follow a warmup at each caller count.
This replay covers a single process and excludes HTTP transport.

```sh
python -m experiments.webhook_extension_threads artifacts/webhook \
  artifacts/webhook/extension-thread-replay.json
```

### Loopback HTTP replay

On macOS arm64 with CPython 3.14.4, the extension reduced HTTP per-call
p95 by about 30–38% against the fastest direct control in each cell.
Every checked response matched. With four clients, the 256 authentic
requests completed in a median of 59.8 ms with Rust and 85.7 ms with
direct Python.
[Raw HTTP timing and parity results](../results/webhook/extension-http.json)

| Workload | HTTP clients | Best direct p95 | Rust extension p95 |
| --- | ---: | ---: | ---: |
| Authentic events | 1 | 0.368 ms | 0.240 ms |
| Authentic events | 4 | 1.634 ms | 1.151 ms |
| Mixed fallback and refusals | 1 | 0.371 ms | 0.232 ms |
| Mixed fallback and refusals | 4 | 1.507 ms | 1.042 ms |

The HTTP replay uses persistent HTTP/1.1 connections to a local benchmark
server on `127.0.0.1`. It uses the existing public selection and the
same mixed fallback and refusal cases as the CPU replay. Each arm serves
the same response format and uses HTTP 200 for accepted outputs and 422
for expected refusals. The client checks the whole outcome and its status.

Per-call p95 includes request encoding, loopback transport, request handling,
response serialization, and client decoding. It is the nearest-rank
percentile of per-case medians over nine measured rounds after warmup.
The HTTP client and server run in one Python process. This is a local
transport comparison without TLS, a reverse proxy, or external services.

```sh
python -m experiments.webhook_extension_http artifacts/webhook \
  artifacts/webhook/extension-http-replay.json
```

### Isolated HTTP server resource use

The Rust extension used **34–48% less warm server CPU per accepted
output** than the lowest-CPU direct Python control across four
workload and client-count combinations on macOS arm64 with CPython
3.14.4. The extension's client-observed p95 was 34–41% lower than the
lowest direct p95. Each comparison reports the strongest measured
direct control for that metric.

| Workload | Clients | Direct / Rust request p95 | Direct / Rust server CPU per accepted output |
| --- | ---: | ---: | ---: |
| Authentic events | 1 | 0.332 / 0.213 ms | 182.39 / 95.31 µs |
| Authentic events | 4 | 0.984 / 0.578 ms | 233.78 / 151.15 µs |
| Mixed fallback and refusals | 1 | 0.327 / 0.214 ms | 180.63 / 99.72 µs |
| Mixed fallback and refusals | 4 | 0.976 / 0.589 ms | 242.29 / 160.61 µs |

Observed peak resident memory ranged from 38.0–39.6 MiB among the
Python controls and 39.0–40.2 MiB for the extension in this run. The
measured CPU savings give a reason to test Rust on a CPU-constrained
service. Memory sizing still needs measurement on the deployment host.
In a second run on the same host, the extension used 33–48% less server
CPU per accepted output and had 37–41% lower request p95 across the
same four combinations.
[Confirmation run](../results/webhook/extension-service-confirmation.json)

The isolated replay starts a fresh server process for each backend and
client-count cell. All three direct Python controls and the Rust extension
serve identical requests through the same HTTP handler. The parent rotates
the arm order, checks every response against the same labels, and records
request p95 as the nearest-rank percentile of per-case client-side medians
across nine measured rounds. The server records its own user plus system CPU
after warmup and after the measured rounds. CPU per accepted output includes
the work done on expected refusals. Peak resident memory is the process
high-water mark at the final snapshot, including startup and warmup.
[Raw timings and resource counters](../results/webhook/extension-service.json)

The benchmark reuses the published 256-event selection and mixed refusal
diagnostic. It captures server CPU and peak memory, which inform sizing.
Provisioned memory, service bills, operator labor, and traffic outside
loopback require independent records for a
[fully loaded comparison](cost-measurement.md).

```sh
python -m experiments.webhook_extension_service artifacts/webhook \
  artifacts/webhook/extension-service-replay.json
```

### External JSON conformance replay

All six implementations matched the expected outcome on all **271
comparable cases** from a pinned revision of JSONTestSuite. This includes
93 accepted values, 174 grammar refusals, two duplicate-key refusals,
and two input-size refusals. The latter four exercise Distill Anything's
stricter input policy. Rust handled all 93 accepts directly and deferred
all 178 refusals. The standalone native extractor also deferred all 12
fixtures whose bytes could not enter the UTF-8 text API. The 35 fixtures
marked implementation-dependent upstream are recorded as excluded.
[JSONTestSuite labels](https://github.com/nst/JSONTestSuite/tree/1ef36fa01286573e846ac449e8683f8833c5b26a#readme)
· [Measured counts and commitments](../results/webhook/json-conformance.json)

Each fixture is inserted as a value in an unused field alongside a known
webhook branch. The interpreted and compiled Python workflows, all three
fixed-path controls, and the Rust extension with Python fallback must
agree on the branch or refusal, including the returned reason and fallback
flag. This tests parser behavior on externally authored inputs within a
locally constructed webhook. The suite is public and this run measures
correctness only.

Run the native workflow manually to replay on the supported CI platforms,
or use the following commands from the repository with the extension
installed. The runner checks a commitment to every fixture name and its
raw bytes.

```sh
git init artifacts/json-test-suite
git -C artifacts/json-test-suite remote add origin https://github.com/nst/JSONTestSuite.git
git -C artifacts/json-test-suite sparse-checkout set test_parsing
git -C artifacts/json-test-suite fetch --depth=1 --filter=blob:none origin 1ef36fa01286573e846ac449e8683f8833c5b26a
git -C artifacts/json-test-suite -c core.autocrlf=false checkout --detach FETCH_HEAD
python -m experiments.webhook_json_conformance artifacts/json-test-suite/test_parsing \
  artifacts/webhook/json-conformance-replay.json
```
