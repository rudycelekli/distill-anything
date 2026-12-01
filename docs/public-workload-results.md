# Public workload results

Distill Anything 0.5.0a5 matched every expected result on 2,380 SPDX,
Unicode and CPython documentation cases. The original workflow and direct
Python controls also matched all 2,380. This includes 676 supported cases
in the public holdout split and three authored critical cases in the safety
split. The compiled workflow used its fallback to refuse the duplicate-key
SPDX input and used zero fallbacks on the 676 supported holdout cases.

## Warm execution

| Workload | Supported holdout cases / clusters | Original median / p95 | Compiled median / p95 | Direct Python median / p95 | Original-to-compiled median speedup |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPDX license inventory | 187 / 98 | 112.167 / 119.792 µs | 6.083 / 6.583 µs | 6.250 / 7.000 µs | 18.44× |
| Unicode lowercase | 421 / 7 | 22.542 / 24.166 µs | 0.750 / 0.792 µs | 0.750 / 0.792 µs | 30.06× |
| Python documentation newlines | 68 / 34 | 66.959 / 72.916 µs | 2.563 / 4.250 µs | 2.458 / 4.042 µs | 26.13× |

The compiled median was 2.7% lower than direct Python for SPDX, tied
direct Python for Unicode, and was 4.3% higher for Python documentation.
These are observed differences from one run. The original arm runs the
prepared, unoptimized workflow. The direct controls implement the same
outputs with strict JSON decoding, Python's lowercase operation, and
Python string replacements respectively.

Each case ran 15 times per arm in one process, with randomized arm order.
The median and nearest-rank p95 summarize the distribution of per-case
medians. Timed execution uses loaded artifacts. The harness measures outcome
verification separately.

## Fresh CLI process

| Workload | Compiled median | Original via rollback median |
| --- | ---: | ---: |
| SPDX license inventory | 54.8 ms | 55.8 ms |
| Unicode lowercase | 83.5 ms | 80.1 ms |
| Python documentation newlines | 84.6 ms | 90.1 ms |

Each row uses 15 launches per arm for one deterministic holdout case, with
a shared OS file cache. The measurement includes Python startup and file
reads. The direct controls have in-process measurements only.

## Scope and reproduction

All three promotion decisions were **INCONCLUSIVE**. The evaluator's
one-sided 95% lower bounds for the compiled workflow's acceptance change
against the original were −3.01 percentage points for SPDX, −34.82 for
Unicode, and −8.43 for Python documentation. The latter two fall below
the −5-point margin despite zero observed misses. Unicode's 421 cases
cover seven blocks. Public labels and split assignments are visible to
the compiler authors. Independent approval and a fully loaded cost
comparison are still outstanding.

The run used CPython 3.13.13 on Darwin arm64 and completed at
2026-12-01 03:17 UTC. Run the command below from compiler commit
`eb7de8ff5d68e32f6cd67a3e3433f1cb8caeb50c` with a fresh output directory.
Use `--fetch` to retrieve missing inputs. The runner verifies all five
source checksums. [Method and source provenance](public-benchmark.md) ·
[Machine-readable aggregate](../results/public-workloads/eb7de8f.json)

```sh
python -m examples.public_benchmark artifacts/public-workloads-replay \
  --sources artifacts/public-corpus-input --fetch --repeats 15
```
