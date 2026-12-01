# Qualifying a workload

A paired report is evidence for one bounded workload. The `qualify` command
checks the report for consistency and applies a fixed threshold profile.
Successful qualification is scoped to the pinned artifact, suite, and
environment examined by the reviewer.

## Freeze the inputs

The evaluator operator manages the labels and reviewer policy in a location
outside the compiler's control. Record the exact tool build, hardware,
concurrency, workload definition, expected shifts, stop rule, and rights
before execution. Pin the candidate after development. Keep the protected
cases and reference labels out of compiler inputs.

Create a policy with these fields.

| Field | Value |
| --- | --- |
| `version` | `1` |
| `profile` | `"mvp"` or `"v1"` |
| `artifact_sha256` | Artifact's verified content identity |
| `suite_sha256` | Canonical commitment returned by `distill digest` |
| `oracle_source_sha256` | SHA-256 of the bytes of the installed `distillanything/evaluate.py` |
| `baseline_sha256` | Optional pin for an independently selected reference in `variant_hashes.baseline` |
| `oracle` | Identity from the selected `ExactJSONOracle` or `VerifyAnythingOracle` in the evaluator environment |

The policy hash comes from `distill digest POLICY` and should come to the run
operator through a trusted reviewer channel. Hashes detect substitution
relative to a trusted commitment. They do not prove when a policy was frozen,
who owns labels, or who reviewed them.

## Execute and submit evidence

```sh
distill verify artifact.json --trace development-trace.json --artifact-sha256 "$ARTIFACT_SHA"
distill evaluate artifact.json protected-suite.json --oracle exact-json -o report.json
distill qualify report.json policy.json --policy-sha256 "$POLICY_SHA" -o disposition.json
```

Evaluation returns 3 for inconclusive exploratory evidence and 4 for a
demonstrated gate failure. Qualification can return 0 for `ACCEPT`, 3 for
`INCONCLUSIVE`, 4 for `REJECT`, or 2 for malformed or mismatched evidence.
Its receipts bind identities and report outcomes. The verifier's
`INCONCLUSIVE` outcome represents observation failure and blocks acceptance.
Critical demonstrated failures block qualification.

To evaluate a reviewer-owned direct baseline, pass the approved callable with
`reference=` and its exact source or bundle hash with `reference_sha256=`
to the evaluator SDK. The original artifact baseline remains available as its
fallback and is reported separately. Pin the direct reference in the policy
when it is the comparison arm.

## Cost ledger and review

The optional qualification ledger is distinct from the standalone
`economics` CLI's attempt list. It is a JSON object with `version: 1`,
`report_sha256`, `basis` (`"measured"` or `"illustrative"`), and `cases`.
The latter maps each holdout case ID to a `baseline` and `candidate` object
with an `evidence_sha256` and a `costs` object. Provide all named attempt
cost categories from `distillanything.economics.CATEGORIES` in USD
nanodollars. Include failed case attempts and charge for verification,
fallback, and retries. Attach the cost of every repeat to its case/variant
line, with the same repeat count across the pair. The accepted-outcome
denominator requires successful results on the supported workload. A
controlled rejection of an unsupported input guards the contract and still
incurs cost. It earns no supported-outcome credit.

Submit review JSON with `version: 1`, a `reviewer` identifier, `decision`
(`"APPROVE"` or `"REJECT"`), `policy_sha256`, `report_sha256`, and
`ledger_sha256`. The reviewer examines raw measurements and attests to
evidence authority, independence, representativeness, and attribution outside
this tool. Share the review digest through the trusted reviewer channel.
There is no identity lookup or signature authentication in the protocol.

```sh
distill qualify report.json policy.json --policy-sha256 "$POLICY_SHA" \
  --ledger costs.json --review review.json --review-sha256 "$REVIEW_SHA"
```

| Gate | MVP | v1 |
| --- | ---: | ---: |
| Absolute quality on held-out and supported-shift cases | 90% | 95% |
| Paired cluster lower bound on each supported cohort | ≥ −5 pp | ≥ −2 pp |
| Fully loaded holdout cost reduction | ≥ 2× | ≥ 5× with bootstrap lower bound ≥ 2× |
| Median speedup for all holdout inputs and the supported cohort | ≥ 1.5× in each | ≥ 2× in each |
| p95 for all holdout inputs and the supported cohort | Reported | No regression in either |
| Known unsupported inputs handled | ≥ 95% | ≥ 95% |
| Critical case failures | 0 | 0 |

The paired cost interval resamples entire clusters with a fixed seed and takes
the lower 5th percentile across 1,000 resamples. Treat a resample with zero
accepted outcomes or zero candidate cost as a zero contribution to the lower
bound. Study planning and interpretation require an independent sampling
design.

### Latency

Timing reflects the runner recorded in the provided report. For each arm,
qualification takes the median of the repeats for each case, then reports
the median and nearest-rank p95 of those case medians in nanoseconds.
`timing` summarizes the mixed holdout. Its `supported` and `unsupported`
entries show the same statistics for cases grouped by their expected
behavior. Cases with mismatched outcomes still contribute to timing.
Both the mixed holdout and supported cohort must pass the timing gates.
Keep cold start, end-to-end service latency, queueing, and combinations of
fallback and load in the review packet when appropriate.

For example, a local loop over 256 GH Archive pull request events and 26
injected duplicate-key refusals measured supported p95 of 141.3 µs for the
direct fused Python control and 141.9 µs for the compiled Python workflow.
Refusal p95 was 2.4 µs and 5.6 µs respectively. Every expected outcome
matched over five repeats. This diagnostic uses the published
[webhook workflow and direct controls](webhook-benchmark.md).

An `ACCEPT` per workload does not confer deployment authority or establish the
brief's cross-workload v1, commercial, drift, or adoption gates.

## Commercial sensitivity

`distill sensitivity SCENARIO` accepts `baseline` and `candidate` standalone
attempt lists, `investment` and monthly incremental `maintenance` in USD
nanodollars, and monthly accepted-outcome `volume`. It reports exact savings
and payback under measured performance and three one-factor stress cases.
Half volume leaves maintenance fixed. The fallback scenario doubles the
candidate's measured fallback cost and holds acceptance and cost per fallback
constant. The compute scenario raises candidate compute cost by 25%.
This calculation requires both variants to have accepted outcomes. The
commercial decision also depends on whether the supplied costs and assumed
volume are representative. Keep one-time investment and maintenance out of
recurring attempt costs when entering them separately for payback.

Every scenario also gives the smallest whole monthly volume for positive
savings and for payback within six months. These thresholds use the same
planned volume as the input. For `half_volume`, a threshold of 200 means
the plan needs 200 monthly accepts before the stress case reduces it to
100. `null` means higher volume cannot recover the candidate's costs in
that scenario. These projections depend on the supplied costs and the
assumption that acceptance and unit costs stay constant as volume changes.

## Compare monitoring windows

Use matching verifier builds, runtime measurement scopes, and hardware.
Have the evaluator operator pin a policy for each window. Supply both
qualification receipts when measured costs are available.

```sh
distill drift previous.json current.json previous-policy.json current-policy.json \
  --previous-sha256 "$PREVIOUS_POLICY_SHA" --current-sha256 "$CURRENT_POLICY_SHA" \
  --previous-cost previous-qualification.json --current-cost current-qualification.json
```

`FREEZE` flags a critical current failure, a drop of more than two percentage
points in candidate accepted outcomes, or a fully loaded cost increase
above 20%. `CLEAR` requires comparable observed quality and measured cost
without a trigger. `INCONCLUSIVE` marks missing comparable evidence. The
receipt also reports fallback and p95, the total variation distance between
declared cluster mixes, and both version identities. Cluster mix is diagnostic
and depends on stable cluster labels over time. This command evaluates
supplied windows. Collection, scheduling, rollback and deployment decisions
belong to the operator.
