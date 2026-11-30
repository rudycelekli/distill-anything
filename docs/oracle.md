# Outcome oracles

## Built-in exact JSON oracle

Use `--oracle exact-json` with `distill evaluate` to record per-attempt,
versioned oracle evidence with no optional installation. New custody locks
use this engine by default. It compares the returned status and value
against the reviewer-held reference using canonical JSON bytes and strict
JSON value types. The expected output and observed value stay in memory.
The private report records decision codes and evidence commitments. Protect
private evidence even when it contains digests.

## Verify Anything adapter

The optional adapter evaluates Distill Anything outcomes with the built-in
`file_equals` check in Verify Anything 0.1.0a1. Install it from an approved checkout or wheel in the evaluator's Python
environment. Pin and record the exact source revision and wheel digest
used for each protected evaluation. The core Distill Anything package
works independently of the optional verifier installation.

```sh
git -C /path/to/VerifyAnything rev-parse HEAD
python -m pip install /path/to/VerifyAnything
```

Select the adapter explicitly when running evaluation.

```sh
distill evaluate artifact.json reviewer-suite.json --oracle verify-anything -o report.json
```

The report retains a digest of each adapter receipt, alongside its verdict
and reason code.

The evaluator operator owns the suite, its expected values, and the verifier
installation. Freeze the suite and verifier hashes before evaluation, grant the
optimizer no access to expected labels or policies, and use an independent
reviewer for decisions based on protected results. Running the adapter against
the built-in development fixtures checks the integration. Those fixtures carry
no claim of independent ownership.

## Evaluation contract

```python
from distillanything.oracle import VerifyAnythingOracle
from distillanything.runtime import Outcome

oracle = VerifyAnythingOracle()
case = {"supported": True, "expected": {"title": "quarterly review"}}
decision = oracle.evaluate(case, Outcome("ok", {"title": "quarterly review"}))
assert decision.accepted
```

The adapter stages one private directory for the reference and one for the
observation. The reference envelope comes from the supplied case, and the
observed envelope comes from the workflow interpreter's return value. Both
contain a status and a value. A supported case requires `ok` and an exact
canonical JSON match. An unsupported case requires `inconclusive` and a null
value. The verifier independently reads the two staged files and applies the
versioned built-in check. The contract requires the observed file and permits
that file alone to differ. Both files must fit within the two-million-byte
limit. Observation errors produce `INCONCLUSIVE`. A demonstrated result
mismatch produces `REJECTED`.

Adapter receipts identify the contract, observed snapshot hashes, and checker
codes. They exclude raw labels, raw output, and exception details. Raw
envelopes exist briefly in private temporary files, which are removed on normal
return or a handled exception. Reviewers should use an approved ephemeral local
filesystem for confidential data and account for interruptions and filesystem
retention. Hashes can expose low-entropy values to guessing. Store receipts
under the same access controls as evaluation inputs.

The adapter runs in the evaluator process through the local Python SDK. It
starts no shell, makes no network calls, and adds no verifier dependency to
the workflow runtime. Version checking catches unsupported engines. The
operator is responsible for package provenance, process separation from the
optimizer, and labels whose authority can be independently established.
