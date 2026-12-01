# Public nested webhook benchmark

Both implementations matched all 512 expected holdout outputs on all nine
measured rounds. The preselected direct implementation had lower primary
p95 latency. Fully loaded cost is unresolved. [Raw holdout report](../results/webhook/holdout.json)

| Measure | Direct Python | Compiled Distill |
| --- | ---: | ---: |
| Exact holdout cases | 512 / 512 | 512 / 512 |
| p95 of per-case warm medians, primary | 305.292 µs | 324.959 µs |
| Pooled warm p95 across calls | 809.375 µs | 514.583 µs |
| Setup for the timed run | 0.006 ms | 1.793 ms |
| Batched execution, nine rounds | 1.631 s | 2.122 s |
| Batch verification, nine rounds | 1.340 ms | 1.310 ms |
| Reference cost per million accepted results | $0.366 | $0.477 |

The compiled path was 6.4% slower on the chosen p95 measure and took
30.1% longer in batched execution. The pooled tail favored the compiled
path in this run. The two p95 measures summarize different populations.
Timing used one macOS arm64 host with CPython 3.14.4. These results
support keeping direct Python for this workflow.

An immediate replay reproduced the exact input and output commitments
and all 512 matches per arm. Direct Python again led on the primary
p95 (175.000 µs versus 196.792 µs). It also led on pooled p95 in the
replay (181.542 µs versus 204.333 µs). This was a second execution on
the same cases. The difference between runs makes the pooled tail
result sensitive to run conditions. [Raw replay report](../results/webhook/replay.json)

The cost row multiplies measured setup, execution, and verification
time by GitHub's $0.062/minute macOS list rate, prorated continuously.
It is a comparison on the local timing data and excludes invoicing
and billing granularity, archive ingestion, transport, labor, and
maintenance. No approved receipts were available for these costs.
Both fully loaded totals remain unset, so this run cannot qualify
economic savings. [GitHub runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing)

## Contract

The task is to extract the pull request's base branch from
`/payload/pull_request/base/ref`, trim whitespace, and lowercase the result.
The input contract preserves Distill's strict JSON behavior, including
duplicate member refusal, finite numbers, depth and UTF-8 size limits.
The Python artifact declares a single baseline fallback. Direct controls
classify terminal refusals in one attempt while returning the same outcome.

## Source and holdout

Use authentic `PullRequestEvent` records from the GitHub public timeline
collected by GH Archive. Records are processed as the original UTF-8 JSON,
apart from removal of the archive's line delimiter. These records preserve
the nested event data. A deployment study requires separate HTTP webhook
deliveries and transport measurements. [GH Archive](https://www.gharchive.org/)
· [GitHub webhook payload documentation](https://docs.github.com/en/webhooks/webhook-events-and-payloads)

Development uses 128 repositories from the 2025-02-03 14:00 UTC archive.
Holdout uses 512 repositories from the 2025-04-07 14:00 UTC archive and
excludes every repository selected for development. Each split keeps one
supported event per repository. The independent standard-library labeler
provides the expected branch string. The public corpus permits reproduction.
A separately controlled protected dataset and independent review are
additional promotion requirements.

The development p95 values were 291.292 µs for the bound strict decoder
with a container-only depth walk, 317.542 µs for the conservative depth
shortcut, and 330.500 µs for fixed indexing with the shared decoder.
All three passed the nine authored contract checks and all 128 development
labels. The fastest eligible control from this set was selected before the
holdout. [Raw development report](../results/webhook/development.json)

The frozen manifest pins the development report, sampled artifact,
benchmark source, winning direct baseline, and a drand round that is
scheduled after the manifest is pushed. The sampler ranks holdout
repositories and their events using randomness from that round. The
archive timestamps predate the freeze. No source rows, repository IDs,
branch names, or labels are published with the results.

The GitHub freeze commit was visible before drand quicknet round
34432502 was scheduled. The runner confirmed the round using two or
more agreeing relays and the signature hash. A separate BLS verification
with the pinned drand client matched the reported signature and randomness.
[Frozen commit](https://github.com/rudycelekli/distill-anything/commit/d55f1adfbf80cf60a64139f99196340e1c991416)

## Measurement

- Compare three direct controls on development using p95 of per-case
  latency medians. Eligible controls must first match the authored strict
  contract checks and every sampled expected result. Resolve ties by
  control name. Keep the selected control fixed for the holdout.
- Use one warmup and nine measured rounds per arm, rotating arm order.
  Report the nearest-rank p95 of per-case medians and pooled p95. Check
  exact result, reason, and fallback status against the authored contract.
  Check all sampled results on every round. Report the exact count rather
  than extrapolating to unseen customer traffic.
- Time setup, batched execution, and batch verification separately. The
  runtime measurement starts with a decoded Python string containing the
  original JSON. It includes JSON parsing and the transformation. Archive
  ingestion, process startup, and HTTP handling are outside the timing.
- Apply a public runner list rate only as an explicitly prorated reference.
  Evaluate fully loaded cost per accept with attributed compute, verification,
  operator review, and allocated development and maintenance receipts.
  Preserve unknown components as unknown. [Cost measurement](cost-measurement.md)

## Open-source webhook body examples

A separate conformance run passed all 28 pull-request payload examples
in the MIT-licensed Octokit Webhooks repository at commit `aa80c24`.
These fixtures contain the bare HTTP webhook body shape, where the path
is `/pull_request/base/ref`. The run checks payload compatibility.
Its labels and results are separate from the archive timings and holdout.
[Pinned Octokit examples](https://github.com/octokit/webhooks/tree/aa80c24a3f55354465b8b1438d33dd5602956d0d/payload-examples/api.github.com/pull_request)
· [Conformance checksums](../results/webhook/octokit.json)

## Reproduce

Use Python 3.14.4 on macOS arm64 from commit `75444e8` to replay the
original comparison with the measured codec version. The two
compressed archives total about 312 MiB. The runner checks the development
selection commitment and emits only measurements and commitments.

```sh
mkdir -p artifacts/webhook
curl -fSL https://data.gharchive.org/2025-02-03-14.json.gz -o artifacts/webhook/2025-02-03-14.json.gz
curl -fSL https://data.gharchive.org/2025-04-07-14.json.gz -o artifacts/webhook/2025-04-07-14.json.gz
python -m experiments.webhook_benchmark holdout artifacts/webhook artifacts/webhook/reproduced.json \
  --freeze experiments/webhook-study/freeze.json --development-report results/webhook/development.json
python -m experiments.webhook_octokit artifacts/webhook/reproduced-octokit.json
```

Developers who maintain a JSON or JSONL workflow can help test trial setup
and adaptation on another platform. [Five-developer trial](https://github.com/rudycelekli/distill-anything/issues/1)

## Strict codec follow-up

A new experiment freezes the optimized codec and checks 256 records from
the 2025-05-05 14:00 UTC GH Archive hour. It excludes all 640 repository
clusters selected for earlier development and holdout runs. Selection
uses drand quicknet round 34432747, scheduled after the public freeze.
The archived signature also passed a separate BLS check.
[Freeze commit](https://github.com/rudycelekli/distill-anything/commit/504cd6836d01da2b6f470932b4d469d84c97c3d7)
· [Raw follow-up report](../results/webhook/codec-holdout.json)

| Implementation | Exact records | p95 of warm per-case medians | Median batch wall time |
| --- | ---: | ---: | ---: |
| Fixed path with previous codec | 256 / 256 | 323.792 µs | 68.235 ms |
| Fixed path with optimized codec | 256 / 256 | 288.833 µs | 53.121 ms |
| Compiled workflow with optimized codec | 256 / 256 | 294.291 µs | 60.831 ms |
| Frozen direct baseline | 256 / 256 | 287.709 µs | 58.005 ms |

The codec change reduced p95 by 10.8% and median batch time by 22.2%
with fixed-path extraction held constant. The compiled workflow remained
2.3% slower than the frozen direct control on the primary p95 metric.
Each arm matched every sampled label on nine measured rounds and passed
the authored contract checks. The study uses one local macOS arm64 host
and CPython 3.14.4.

From the freeze commit, fetch the third archive in addition to the first
two, then run the follow-up. The runner checks the exact old and new
codec sources before measuring.

```sh
curl -fSL https://data.gharchive.org/2025-05-05-14.json.gz -o artifacts/webhook/2025-05-05-14.json.gz
python -m experiments.webhook_codec_followup artifacts/webhook \
  experiments/webhook-study/codec-freeze.json artifacts/webhook/codec-replay.json
```

The [native webhook experiment](webhook-native.md) reports a subsequent
research result on a fresh repository-disjoint sample, including the
latency of Python fallback.

## Raw input replay

The [raw input implementation](https://github.com/rudycelekli/distill-anything/commit/4cb6baa07f7977760307735ffb8b4b3698661946)
was checked against the existing April 7 holdout selection. Both CLI
invocations used the same compiled `github_pr_base_branch` workflow.
One received the original physical lines via `--input-format raw`.
The other received the same lines encoded as individual JSON strings.
Both exited 0, emitted byte-identical results, and matched all 512 labels.
This is a regression replay of previously evaluated GitHub Events API
records. It supplies conformance evidence for the input format.

| Commitment | SHA-256 |
| --- | --- |
| Selected records and labels | `03f74d5070805f315c5545a60deee03a2809f8e1a8de8825be25a4b356335671` |
| Complete output JSONL bytes in both modes | `16ffe8dbaa41aea6517869145d11729c58ccbc4233ebe01d24868efc83fae86c` |

## Optional field conformance

The scaffold and raw batch CLI matched a direct Python check on 512
public pull-request events. The workflow extracted
`/payload/pull_request/labels/0/name`, stripped whitespace, and lowercased
the result. It returned the explicit default `unlabeled` for 312 events
with no label and used the supplied label in the remaining 200.

The replay took the first 512 eligible events in archive order from
`2025-06-02-14.json.gz` (SHA-256
`fe1962910a3ad13ca85f3d7582c40a1db93c28dbaf235905186b28dd778acc1a`).
Eligible events were `PullRequestEvent` records within the UTF-8 byte
budget with a pull-request object and a labels array that was absent,
empty, or began with a text label name. This is a public conformance
sample from an archive used in earlier experiments.
[Archive retrieval](webhook-native.md)

## Typed field conformance

The [typed pull-request example](../examples/workflows/pull-request-scaffold.json)
matched a direct Python check on 256 public events. Each output retained
the integer pull-request number, the boolean draft status, and the text
base branch. Eleven matched events were drafts.

The replay used the first 256 eligible `PullRequestEvent` records in
`2025-07-07-14.json.gz` in archive order. Each input contained the
event's payload number and pull-request object. Eligible records and
constructed inputs fit the byte budget and had the required field types.
The archive checksum appears in the earlier
[extension holdout report](../results/webhook/extension-holdout.json).
This is a conformance check on a previously used public archive.
