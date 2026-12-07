# Protected holdout custody

An evaluator outside the optimizer's control owns the inputs, labels,
classification policy, grouping, and cost evidence. A real protected run
requires that operator's environment and a trusted channel for commitments.
The workflow here enforces exact file and code identities within that
environment. It cannot establish organizational independence or identity on
its own.

| Role | Access |
| --- | --- |
| Candidate author | Development data, artifact, published protocol, approved aggregate results |
| Custodian | Protected suite, authoritative labels and grouping, frozen artifact, reviewer reference, private runs and cost ledger |
| Reviewer | Frozen commitments, primary evidence, review decision, approval for public aggregate disclosure |

## Internal review

The custodian and reviewer can be the same person on your team when they
control the private cases, labels, cost evidence, and final decision and
are separate from candidate development and tuning. The candidate author
can prepare the artifact and evaluation tooling. The custodian locks the
artifact and the strongest approved direct baseline before opening results,
runs the evaluation in their own environment, and records their decision.
Describe the resulting evidence as an internally independent review.

The custodian should obtain permission for the data and use a separate
checkout, standard user identity, and private work directory. Keep protected
labels off command lines and public runners. Avoid shared temp directories
and shared telemetry. Keep source and package hashes plus trusted timestamps
or equivalent audit records in custodian-controlled storage. The optimizer
should have no access to the protected files. The bounded artifact accepts
only the current input. Verify the installed evaluator and verifier from
trusted packages. New locks use the built-in typed exact JSON oracle unless
the custodian selects `--oracle verify-anything`. Evaluation uses the oracle
recorded in the lock. Run with restricted filesystem and network access when
the private checkout handles confidential data.

## Freeze and evaluate

The custodian receives the exact candidate and commitment through a trusted
channel, builds a suite with `holdout`, `shift`, and `safety` rows, and chooses
an approved profile and repeat count before opening results. Freeze candidate,
suite, verifier identity, and executable source together. Store the returned
lock hash in a separate trusted record. Preserve its timestamp independently.
The lock, raw suite, and report stay in custodian storage.

An exact copy of a protected input must stay in the same split and cluster.
Suite validation reports the two row positions when a repeated input is
assigned to separate groups. Qualification repeats this check using the
report's input hashes. For JSON-object workflows, compare the development
and protected suites before freezing the run:

```sh
python -m distillanything.custody audit-json-groups development-suite.json "$PRIVATE/suite.json" \
  -o "$PRIVATE/group-audit.json"
```

The audit treats valid JSON objects with the same decoded values as equal
even when whitespace, key order, or string escaping differs. It preserves
JSON types and compares malformed or non-object inputs as exact text. An
overlap exits 4 and identifies positions to review by suite and 1-based
row number. A clear result exits 0. Invalid suites, including conflicting
exact duplicates already rejected by suite validation, exit 2. The report
omits case IDs, payloads, labels, and input hashes. Keep it in custody.
Domain-specific near duplicates, shared repositories or customers, and
repeated delivery variants still require the custodian's grouping review.

In a local rehearsal, the audit found no overlap between 128 GH Archive
development events and the existing 282-case public diagnostic suite.
Adding a reformatted copy of one held-out event to development yielded
exactly one reported overlap. [Diagnostic suite](qualification.md#latency)

To make the audit part of the locked run, pass
`--json-development-suite development-suite.json` to both `freeze` and
`evaluate`. Freeze rejects overlaps and binds the canonical development
suite and clear audit digests in the private lock. Evaluation requires the
same development and protected suites, reruns the audit, and checks those
commitments before running the workflow or the reviewer reference. The
public receipt omits the development suite and audit digests. Use this
option when the custodian has access to the development labels and the
workflow consumes JSON objects. Custodian review still covers related but
non-identical events.

The locked rehearsal rejected the injected overlap described above. With
the clear development suite, the compiled workflow and the fused direct
Python reference matched all 282 diagnostic labels in a single replay.

When events include a stable entity identifier, use `--group-pointer /repo/id`
with `audit-json-groups`, or `--json-group-pointer /repo/id` with `freeze` and
`--json-development-suite`. The audit rejects the same entity ID across
development and protected data or across protected clusters, even if the
payloads differ. Use a nonblank string or integer ID that means the same
thing in both suites. A missing or incompatible ID fails the audit for
supported cases. Unsupported cases without an ID still receive exact-input
checks and are counted as unknown identities. Evaluation reads the pointer
from the private lock. The report reveals positions and counts only.

In the public-data rehearsal, `/repo/id` found no shared identity across
128 development and 256 supported diagnostic events. The 26 malformed
refusal cases had no resolvable identity. Adding a different event with a
held-out repository ID triggered one identity overlap while the payload
comparison stayed clear.

```sh
umask 077
mkdir -p "$PRIVATE"
python -m distillanything.custody freeze artifact.json "$PRIVATE/suite.json" \
  --artifact-sha256 "$CANDIDATE_DIGEST" --profile mvp -o "$PRIVATE/lock.json"
python -m distillanything.custody evaluate artifact.json "$PRIVATE/suite.json" "$PRIVATE/lock.json" \
  --lock-sha256 "$LOCK_DIGEST" -o "$PRIVATE/report.json"
```

Use the SHA printed by `freeze` as `LOCK_DIGEST`, obtained from the trusted
lock record. Record the printed `report_sha256` from the evaluation before
review. A successful command exit means the receipt was written. Its
`decision` field holds the evaluation disposition.

## Use a direct implementation

The reviewer can compare with a standalone Python file that defines
`run(text)` and returns `distillanything.runtime.Outcome`. Review that source
and its dependencies in the custodian environment. The file runs with the
custodian process's privileges. Keep the interpreter and dependency bundle
pinned and restrict access to protected data. The CLI executes the exact
approved byte snapshot after checking the lock, suite, and Python runtime
identity. It also checks the source hash before loading the file.
[Example source](../examples/strip_reference.py)

When more than one direct implementation is eligible, select the baseline
before inspecting holdout results. Pass 2 to 8 reviewed Python sources and
the separately recorded digest of the development or regression suite:

```sh
python -m distillanything.custody select-reference "$PRIVATE/development.json" \
  --suite-sha256 "$DEVELOPMENT_DIGEST" \
  --reference "$PRIVATE/reference-a.py" "$REFERENCE_A_DIGEST" \
  --reference "$PRIVATE/reference-b.py" "$REFERENCE_B_DIGEST" \
  -o "$PRIVATE/reference-selection.json"
```

The command interleaves loaded implementations with the same inputs, one
warmup and seven timed calls per case by default. Each reference must match
all exact outputs and expected refusals. Among eligible references it
selects the lowest nearest-rank p95 of the supported case medians, breaking
ties by digest. Exit 3 means no reference met every label. The output contains
metrics and digests only. Keep it with the custody record.
Use the same execution boundary and machine class when interpreting the
selection. The Python files are trusted reviewer code.

To bind the full selection to the freeze, retain the `selection_sha256`
printed by `select-reference` in your trusted record. Use the same
development suite and reviewer runtime used during selection:

```sh
python -m distillanything.custody freeze artifact.json "$PRIVATE/suite.json" \
  --artifact-sha256 "$CANDIDATE_DIGEST" --json-development-suite "$PRIVATE/development.json" \
  --reference-selection "$PRIVATE/reference-selection.json" --reference-selection-sha256 "$SELECTION_DIGEST" \
  --profile mvp -o "$PRIVATE/lock.json"
```

Freeze checks the receipt digest, recomputes its winning arm, and binds
its source digest into the lock. Evaluation requires that exact source
via `--reference` and the locked suite via `--json-development-suite`.
The private lock records the selection receipt digest. The direct-source
workflow below is also available to reviewers with an independently
approved source commitment.

The binding rehearsal used the receipt from 128 development events. It
refused a different eligible reference before evaluation and accepted the
selected source, which matched the compiled workflow on all 282 existing
diagnostic labels. This verifies the handoff on the known public data.

A rehearsal on 128 GH Archive development inputs qualified all three
published direct controls. The fused control led at 177.958 µs p95, with
the strict shared-codec control at 179.125 µs and the delimiter-bound
control at 203.000 µs. This was a single local run of the selector, with
nine measured repeats. [Direct controls and original study](webhook-benchmark.md#source-and-holdout)

```sh
python -m distillanything.custody hash-reference "$PRIVATE/reference.py"
python -m distillanything.custody freeze artifact.json "$PRIVATE/suite.json" \
  --artifact-sha256 "$CANDIDATE_DIGEST" --reference-sha256 "$REFERENCE_DIGEST" \
  --profile mvp -o "$PRIVATE/lock.json"
python -m distillanything.custody evaluate artifact.json "$PRIVATE/suite.json" "$PRIVATE/lock.json" \
  --lock-sha256 "$LOCK_DIGEST" --reference "$PRIVATE/reference.py" -o "$PRIVATE/report.json"
```

The reference hash covers the file's raw bytes. Record the entire dependency
environment separately. The lock also pins the Python implementation and
version, operating system, architecture, and Unicode database version.
The evaluator times the call into each loaded arm. Structural checks on
the returned outcome and the oracle run inside the separate verification
timer. A malformed outcome aborts the run before a report is written.
For references implemented as part of a larger reviewer-controlled harness,
the SDK accepts a callable and a commitment from that harness.

```python
from distillanything.codec import digest, write_new
from distillanything.custody import evaluate_protected, freeze

# reviewer_reference and reviewer_reference_sha256 come from the approved evaluator
lock = freeze(artifact, suite, artifact_sha256=trusted_artifact_sha256, profile="mvp",
              repeats=7, reference_sha256=reviewer_reference_sha256)
write_new(private_lock_path, lock)
# Keep this digest in the private commitment record before running evaluation.
lock_sha256 = digest(lock)
report = evaluate_protected(artifact, suite, lock, lock_sha256=lock_sha256,
                            reference=reviewer_reference, reference_sha256=reviewer_reference_sha256)
write_new(private_report_path, report)
```

## Record the decision and export

The reviewer inspects private run records, source provenance, all rejected
or unsupported attempts, the statistical sampling design, and measured cost
inputs. The optional `review` command records the reviewer's explicit
decision and binds the existing cost ledger, report, and qualification
policy. It creates a digest for the custodian's trusted channel. It performs
no signature or identity authentication. The existing [qualification
command](qualification.md) consumes the pinned review record. Approve only
after checking the measured ledger, including the loaded rates, and the
original evidence. If the custodian and reviewer are the same person,
retain their timestamped custody and approval records in reviewer storage.

```sh
python -m distillanything.custody review "$PRIVATE/lock.json" "$PRIVATE/report.json" "$PRIVATE/ledger.json" \
  --lock-sha256 "$LOCK_DIGEST" --report-sha256 "$REPORT_DIGEST" \
  --reviewer "$REVIEWER" --decision REJECT -o "$PRIVATE/review.json"
```

Use the lock and the SHA printed by `review` to produce the final private
qualification decision. The reviewer approves the evidence, and the command
applies the thresholds in the locked policy.

```sh
python -m distillanything.custody qualify "$PRIVATE/lock.json" "$PRIVATE/report.json" \
  "$PRIVATE/ledger.json" "$PRIVATE/review.json" --lock-sha256 "$LOCK_DIGEST" \
  --report-sha256 "$REPORT_DIGEST" --review-sha256 "$REVIEW_DIGEST" -o "$PRIVATE/decision.json"
```

The qualification command writes the decision and exits with 0 for
`ACCEPT`, 3 for `INCONCLUSIVE`, or 4 for `REJECT`.

For publishing, inspect and approve only the aggregate projection. The
version 2 exporter suppresses each supported or unsupported cohort with
fewer than ten distinct case clusters, even if it contains many rows.
Use clusters that represent the independent units of the task, such as
repositories or customers. The overall evaluation disposition stays
in the private report. The export also omits case and group identifiers,
labels, expected values, row digests, the raw suite hash, oracle receipts
and reviewer identity. The report
commitment uses a nonce kept inside the private lock. Release one fixed
aggregate to avoid comparing successive exports to infer individual outcomes.
Even aggregate counts and timings require disclosure approval. A reviewer can
recompute the public commitment from the private lock and original report.

```sh
python -m distillanything.custody export "$PRIVATE/lock.json" "$PRIVATE/report.json" \
  --lock-sha256 "$LOCK_DIGEST" --report-sha256 "$REPORT_DIGEST" -o public-aggregate.json
```

Add `--include-p95` when the reviewer approves sharing tail latency. This
exports a version 3 receipt with `p95_case_latency_ns` for cohorts with at
least 20 distinct clusters. It uses the same nearest-rank p95 of per-case
execution medians as qualification, separately for each arm. For cohorts
with 10 to 19 clusters, the p95 field is suppressed and the usual aggregate
is available. Cohorts with fewer than 10 clusters are suppressed entirely.
The default export remains version 2.

The installed-wheel export reproduced the [public webhook diagnostic](qualification.md#latency)
from its pinned report. Supported p95 was 141,250 ns for the direct
baseline and 141,875 ns for the compiled workflow across 256 clusters.
On 26 injected refusal cases, the respective p95 values were 2,375 ns
and 5,583 ns. The export and private qualification timing fields agreed
exactly. This replay reused an existing local comparison.

## Practice with synthetic data

Run `python -m examples.reviewer artifacts/reviewer-rehearsal` from the
repository root. The rehearsal exercises a pinned direct reference, paired
outcomes, incomplete cost evidence, and public aggregate export. It uses
the built-in oracle and creates no review approval. Use a separate reviewer
workspace and reviewer-controlled data for qualification.
