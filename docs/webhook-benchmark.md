# Public nested webhook benchmark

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

The frozen manifest pins the development report, sampled artifact,
benchmark source, winning direct baseline, and a drand round that is
scheduled after the manifest is pushed. The sampler ranks holdout
repositories and their events using randomness from that round. The
archive timestamps predate the freeze. No source rows, repository IDs,
branch names, or labels are published with the results.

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
