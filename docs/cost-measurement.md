# Measuring fully loaded cost

Compare the frozen candidate with the strongest eligible direct
implementation on the same held-out inputs. Use the same machine class,
repeats, evaluator, and boundary for both arms. Treat every attempt as a
cost, including retries, timeouts, wrong outputs, and correctly handled
unsupported inputs. The qualification denominator counts supported cases
whose verifier accepted every repeat. Normalize totals by workload
volume when interpreting one-time and shared costs.

## Collect paired observations

Use an independently pinned paired report whose `runs.baseline` entries
are the direct implementation. Past reports can have a serialized
`baseline` and a separate `direct` arm. Generate an appropriate paired
report before applying these cost records. The report requires an oracle
receipt for every observed repeat. Determine the strongest eligible
baseline on development evidence before evaluating the protected split.

Record the cost boundary, artifact identities, measurement window,
machine class, workload volume, rate effective dates, sources, and
reviewer outside both variants' control. Use a separate budget record
for any checkout, preparation, or service cost that spans many cases.
Allocate billed shared costs and measured shared time instead of
silently dropping them from the comparison.

- Capture execution and verification time separately. Capture setup,
  metered usage, network, storage and provider charges where applicable.
  Record both elapsed quantities and the rate basis.
- Capture operator and reviewer time using approved loaded labor rates.
  Record development, training and maintenance totals with the study
  horizon and allocation rule. Attribute costs once when their ledger
  categories overlap.
- A public runner with no usage charge can establish a zero invoice
  amount for that run. That says nothing about deployment opportunity
  cost or staff time. A public list price applied to measured time is a
  reference-price estimate.

## Ingest the manifest

```sh
distill-workflows cost-template private/report.json \
  --report-sha256 "$TRUSTED_REPORT_SHA256" -o private/observations.json
```

The template includes both arms and every holdout repeat, including rejected
and unsupported attempts. It binds each row to its oracle receipt and
initializes every amount to `null` by default. Fill the observations from
attributable records and add any shared allocations. Leave unknown amounts
as `null`.
The template contains case identifiers and belongs in the evaluator's
private workspace.

### Price execution and verification samples

For a paired report with wall-time samples, supply a pinned rate document
to prefill `compute` and `verification`. Each rate is in USD nanodollars
per nanosecond. Use `null` for a category whose timing rate is unknown.

```json
{
  "version": 1,
  "baseline": {
    "compute": {
      "nanodollars_per_unit": {"numerator": 31, "denominator": 30000},
      "rate_basis": "reference",
      "rate_sha256": "<64 lowercase hex characters>"
    },
    "verification": null
  },
  "candidate": {"compute": null, "verification": null}
}
```

```sh
distill-workflows cost-template private/report.json \
  --report-sha256 "$TRUSTED_REPORT_SHA256" \
  --timing-rates private/rates.json --timing-rates-sha256 "$TRUSTED_RATE_DOCUMENT_SHA256" \
  -o private/observations.json
```

The command reads `samples_ns` for compute and `verification_samples_ns`
for verification. It requires one sample per repeat in each requested
series. Each usage commitment binds the report hash, case ID, variant,
one-based repeat, series name, and quantity. Both successful and refused
attempts receive rate observations. Categories outside the supplied timing
rates remain unknown.

Use an approved contracted rate only when the rate applies to the measured
wall-time boundary. An execution sample can include fallback CPU and time
spent waiting. Attribute that usage once. Use `reference` when pricing
elapsed time for illustration. Other charges, rounding, and shared
operations still require attributable records.

In the [public webhook timing diagnostic](qualification.md#cost-ledger-and-review),
pricing both timing categories over 282 cases, five repeats, and two arms
produced 5,640 illustrative observations. The other 22,560 slots stayed
unknown, so the cost result remained incomplete and emitted no ledger.
The conversion used the public macOS list rate and continuous prorating.
[GitHub Actions runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing)

### Record evidenced zero per-attempt costs

If the same evidence establishes a zero per-attempt cost for every repeat
and case in an arm, declare the category once. Use the canonical paired
report digest and map each category to the digest of its underlying
evidence. Leave categories with mixed or missing evidence out of this map
and record any known costs individually.

```json
{
  "version": 1,
  "report_sha256": "<paired report SHA-256>",
  "baseline": {"tools": "<zero-tools evidence SHA-256>"},
  "candidate": {}
}
```

```sh
distill-workflows cost-template private/report.json \
  --report-sha256 "$TRUSTED_REPORT_SHA256" \
  --zero-costs private/zero-costs.json --zero-costs-sha256 "$TRUSTED_ZERO_COSTS_SHA256" \
  -o private/observations.json
```

The declaration applies to the specified arm only. It works with timing
rates when each arm and category has a single source. Shared allocations
such as development or maintenance must still be recorded when applicable.
Keep the declaration, underlying receipts, and report in reviewer custody.

### Review and build the ledger

`distillanything.measurement.build_ledger` accepts the paired report and
an observations document, with two separately supplied canonical JSON
commitments. An observations document has four fields.

| Field | Meaning |
| --- | --- |
| `version` | `1` |
| `report_sha256` | Commitment to the exact paired report |
| `attempts` | Each holdout case ID maps to `baseline` and `candidate` lists, in report repeat order |
| `allocations` | Shared cost observations and their allocation weights; use `[]` when the attempt records account for all costs |

Each attempt is an object with `oracle_evidence_sha256` copied from the
corresponding repeat receipt and a `costs` object with every key in
`distillanything.economics.CATEGORIES`. A cost value is one of:

| Form | Required evidence |
| --- | --- |
| `null` | Amount is unknown |
| `{"kind":"zero","evidence_sha256":"…"}` | Evidence that the category adds zero cost in this scope, including confirmed inapplicability |
| `{"kind":"billed","nanodollars":100,"evidence_sha256":"…"}` | Attributable invoice, pay record, or equivalent settlement evidence |
| A `rate` observation | Measured usage, an exact rate, and separate source commitments |

A rate observation has this shape. The quantities and rate here are
examples.

```json
{
  "kind": "rate",
  "unit": "second",
  "quantity": 25,
  "nanodollars_per_unit": {"numerator": 100000, "denominator": 1},
  "rate_basis": "contracted",
  "usage_sha256": "<64 lowercase hex characters>",
  "rate_sha256": "<64 lowercase hex characters>"
}
```

Use `contracted` for a documented attributable rate such as an approved
load-adjusted internal labor rate or a paid tariff. Use `reference` for
assumed rates and public list-price conversions. If a bill rounds
individual jobs or includes idle machine time, meter the actual billed
unit or allocate the invoice itself.

Each shared allocation has `variant`, `category`, `weights`,
`observation`, and `allocation_sha256`. `weights` is a nonempty map
of included holdout IDs to positive integer weights. The observation
has the same form as an attempt cost. The last field commits to the
preregistered allocation method, horizon, and source details. For
example, allocate a release's development cost over the deployment
horizon using throughput weights. Submit only the slice attributable
to the measured holdout window. Costs remain rational until final
rounding. The tool rounds each variant/category subtotal to the
nearest nanodollar with ties up and distributes rounding remainder
by largest fractional share, then case ID.

From the evaluator environment, use `distill measure-costs REPORT OBSERVATIONS
--report-sha256 HASH --observations-sha256 HASH -o MEASUREMENT`.
Add `--ledger-only` to produce the qualification ledger when all categories
are valued. An incomplete or illustrative result exits 3.

Use `--coverage-only` to identify what evidence to collect for either arm.
For each arm and category it counts measured, illustrative, and unknown
per-attempt observations and shared allocation shares separately. One
allocation can contribute a share to multiple cases. `cases_with_unknown`
counts a case once in that category even if several repeats or shares are
unknown. Unused count keys are omitted. The report contains no monetary
amounts, case IDs, commitments, or qualification ledger. Use the same
pinned inputs as the full command. The exit status still reflects cost
coverage and basis.

Replaying the 282-case public timing diagnostic with `--coverage-only`
found 2,820 illustrative timing observations and 11,280 unknown entries
in each arm. Human oversight remained unknown for all 282 cases in both
arms. The exit code remained 3.

The matching SDK helper is:

```python
from distillanything.codec import MAX_REPORT, load, write_new
from distillanything.measurement import build_ledger

measurement = build_ledger(
    load("private/report.json", limit=MAX_REPORT),
    load("private/observations.json", limit=MAX_REPORT),
    report_sha256=trusted_report_sha256,
    observations_sha256=trusted_observations_sha256,
)
write_new("private/measurement.json", measurement)
if measurement["ledger"] is not None:
    write_new("private/costs.json", measurement["ledger"])
```

An explicit unknown preserves the known subtotal and returns
`incomplete` with no ledger. A fully valued report using reference rates
emits an `illustrative` ledger, which cannot satisfy the measured-cost
gate. A complete report with evidenced zeros, settled amounts, or
measured usage at contracted rates emits a `measured` ledger for
independent review.

In the synthetic reviewer rehearsal, a blank template covered 60
attempts across 30 holdout cases. Passing it to `measure-costs` returned
exit 3, listed all 600 unknown cost slots, and emitted no ledger.
Run `python -m examples.reviewer DIR` for the combined example. It records
120 local-only inference and tool zeros, applies illustrative timing rates
to 120 execution and verification slots, and leaves 360 slots unknown.
The result is incomplete and emits no ledger.

The helper validates scope, repeat coverage, commitments, and exact
arithmetic. It cannot establish that supplied records are authentic,
that their costs are attributable, or that costs were charged exactly
once. The reviewer checks those properties against the primary
records. Keep the case-level assessment and accounting artifacts
under evaluator access controls. Publish aggregates and approved
commitments after review.
