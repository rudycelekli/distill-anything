# Unicode NFC holdout and cost comparison

**Decision** Keep the direct implementation for this workload. Both
implementations matched the public conformance labels. The direct path
used less measured runtime and less priced runtime plus verification.
Production qualification remains **INCONCLUSIVE**.

## Holdout provenance

GitHub Actions recorded the frozen candidate, reference driver and source
checksum at 15:32:21 Eastern on November 30, 2026, 150 seconds before
the committed drand Quicknet round 34422509. The frozen driver used the
pulse to rank Unicode canonical equivalence groups. It selected
512 groups for the primary sample and 128 disjoint groups for the
decomposed-input shift. Each group contributed one case. Its expected
output came from the Unicode Consortium's versioned NFC conformance
file. Selected labels were supplied only to the evaluator. The candidate
received individual inputs through its bounded runtime.

The GitHub runner checked relay agreement and the signature digest. A
separate verification with the official drand client verified the BLS
signature against the pinned Quicknet public key and matched the runner's
pulse. The source file and sampled cases are public and reproducible.
This gives externally determined assignment and reference labels. The
study driver and GitHub repository are project-controlled, and there is
no designated external custodian for a private holdout yet. Canonical
equivalence grouping provides diagnostic separation. Sampling from a
conformance suite also leaves dependence across Unicode mechanisms.

[Preregistration](https://github.com/rudycelekli/distill-anything/commit/2fcd8b3df2dd3ff6eeac2661a974a0d1140eb7ef) ·
[Hosted run](https://github.com/rudycelekli/distill-anything/actions/runs/46507186635) ·
[Unicode conformance source](https://www.unicode.org/Public/14.0.0/ucd/NormalizationTest.txt) ·
[drand protocol](https://docs.drand.love/docs/specification/)

## What was measured

The direct path applies the same UTF-8 input guard and calls CPython's
native `unicodedata.normalize("NFC", text)` directly. The candidate loads,
verifies and prepares its workflow once, then runs the same native
normalizer through the compiled dispatch path. Both arms construct the same
outcome type. The runner alternates their order for eleven measurement
blocks. Each block includes 216 repeats of the same 640 cases. The report
retains process CPU and elapsed time separately for execution and reference
label verification. Both implementations refused the two out-of-budget
critical inputs.

| Result | Direct CPython | Compiled |
| --- | ---: | ---: |
| Distinct supported labels matched | 640/640 | 640/640 |
| Accepted timed attempts | 1,520,640 | 1,520,640 |
| Median execution block | 135.7 ms | 182.7 ms |
| Execution including one arm-specific setup | 1.499 s | 2.018 s |
| Verification | 0.279 s | 0.282 s |
| Prorated reference rate per million accepted attempts | $0.000117 | $0.000151 |
| Fully loaded cost | Unmeasured | Unmeasured |

The candidate took 34.6% longer at the median and its prorated cost per
accepted attempt was 29.4% higher. Repeats stabilize timing and supply
zero additional independent quality cases.

The price conversion applies GitHub's published Linux runner reference
rate of $0.006 per minute to measured execution and verification. Standard
public-hosted Actions usage is free under GitHub's billing policy. The
conversion excludes shared runner provisioning and the wait for the beacon.
An actual paid job may round time to the minute. Human oversight, original
development, maintenance, and production overhead are unpriced. The cost
ingestion pipeline requires attributable records for every category before
it emits a measured ledger. [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) ·
[Runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing)

## Reproduce

Check out the [preregistered revision](https://github.com/rudycelekli/distill-anything/tree/2fcd8b3df2dd3ff6eeac2661a974a0d1140eb7ef)
with Python 3.11 and a Unicode 14.0.0 runtime. The driver checks its own
reference hash, verifies the candidate and trace, and checks the downloaded
Unicode data before evaluation.

```sh
python3.11 -m experiments.unicode_nfc experiments/unicode-nfc/freeze.json /tmp/public-nfc.json
```

Use the separately published [BLS verifier](../experiments/verify-beacon.mjs)
with Deno and `--allow-net=api.drand.sh` to confirm the pulse. The public
[measurement report](../results/unicode-nfc/hosted-report.json) and
[provenance](../results/unicode-nfc/provenance.json) retain timing blocks,
outcomes and commitments. Use the separate [custody workflow](holdout-custody.md)
for evaluator-held data and [cost ingestion](cost-measurement.md) for actual
invoice, usage, labor and development records.
