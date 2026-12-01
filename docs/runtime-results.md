# Runtime benchmark results

The compiled and direct Python implementations matched every expected
outcome on each runner. Each round included 8,192 inputs per workload.
Nested ticket extraction accepted 7,397 inputs and refused 795 with
missing, malformed, or non-text values. The compiled arm used its declared
fallback on those 795 inputs. Line normalization accepted all 8,192 inputs
with zero fallbacks.

## Hosted measurements

Each cell lists the **compiled / direct Python** medians from nine timed
rounds. Compare arms within the same row. Runner images and CPUs vary.

| GitHub runner / CPython | Workload | Prepared µs per record ↓ | Buffered JSONL records/s ↑ |
| --- | --- | ---: | ---: |
| Linux x86_64 / 3.13.18 | Nested ticket extraction | 12.49 / 9.47 | 27,682 / 31,371 |
| Linux x86_64 / 3.13.18 | Line normalization | 1.75 / 1.53 | 46,677 / 48,271 |
| macOS arm64 / 3.13.17 | Nested ticket extraction | 8.07 / 7.08 | 37,338 / 41,071 |
| macOS arm64 / 3.13.17 | Line normalization | 1.11 / 0.97 | 59,136 / 56,362 |
| Windows AMD64 / 3.13.17 | Nested ticket extraction | 10.99 / 8.42 | 31,939 / 36,495 |
| Windows AMD64 / 3.13.17 | Line normalization | 1.70 / 1.20 | 50,620 / 55,285 |

Direct Python had lower prepared latency in every row. It also had higher
buffered JSONL throughput in five of six rows. Compiled line normalization
processed about 5% more records per second on the macOS runner. That result
comes from one hosted run per platform.

## Method and reproduction

The nested direct arm uses the engine's strict JSON decoder with fixed
Python indexing and string operations. The text direct arm uses Python
string replacements and stripping. Both arms use the same input guard,
outcome type, and JSONL driver. The prepared measurement times a block
of calls with the artifact already loaded. The JSONL measurement adds
UTF-8 decoding, output encoding, and ordered reads and writes in memory.
Both measurements include refused inputs and fallback execution.

The harness warms both arms, alternates which arm runs first, and checks
all returned statuses and values against the expected labels outside
each timed block. The archived reports retain all nine durations, fixture
and artifact commitments, and source checksums. Measurements exclude
process startup, disk and network I/O, compilation, review, and labor.
Generated fixtures support regression and performance analysis. Production
promotion requires a controlled holdout and fully loaded cost evidence.

Replay from commit `2ffa304` in the repository root. Pass a new report path.

```sh
python -m examples.runtime_benchmark artifacts/runtime-replay.json --cases 8192 --rounds 9
```

[Hosted benchmark run](https://github.com/rudycelekli/distill-anything/actions/runs/46567811456) ·
[Install and regression matrix](https://github.com/rudycelekli/distill-anything/actions/runs/46567802067) ·
[Public workload results](public-workload-results.md)

- [Linux x86_64 / 3.13.18](../results/runtime/2ffa304-linux-x86_64.json)
- [macOS arm64 / 3.13.17](../results/runtime/2ffa304-darwin-arm64.json)
- [Windows AMD64 / 3.13.17](../results/runtime/2ffa304-windows-amd64.json)
