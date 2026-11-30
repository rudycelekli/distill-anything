# Upstream research for Distill Anything

Reviewed November 30, 2026, using three shallow Git checkouts and the public repositories.
Package versions below come from the checked-out manifests. A manifest version does
not establish registry publication. This is a source and published-evidence audit.
The upstream runtimes and their reported experiments were not rerun locally.
No upstream code or assets are included in Distill Anything.

| Project | Audited revision | Package version | Project license | Primary comparison |
| --- | --- | --- | --- | --- |
| REA | `4b19f283d349cfa32589122635a084e9d87067f4` | `rea-agents` 7.0.0 | MIT for REA code | Which assertions follow from the retained evidence? |
| rust-anything | `1cc3cd4f618cc0f07305d901122240732fce4098` | 5.1.0 | MIT OR Apache-2.0 | Does a port preserve the behavior of the original? |
| Craft Anything | `d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e` | 0.6.1 | MIT OR Apache-2.0 for code | How closely does a new artifact match the studied target? |

## REA

**Architecture.** The Node/TypeScript host exposes CLI and MCP surfaces for
inspection and evidence queries and delegates work to artifact-specific providers.
Its contract layer distinguishes provider and environment identity, artifact
identity, observation scope, and unresolved questions. In the offline OpenAPI
lane the result asserts declarations with source pointers. It does not establish
whether a live service implements those declarations. The importer retains the
artifact hash, unresolved references, and diagnostics for partial or malformed
inputs. A filtered or paginated view has a different identity from the complete
retained evidence. Page exhaustion does not assert full source coverage. This is
a useful model for returning concise benchmark summaries with independently
inspectable rows. [CLI and MCP overview](https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/README.md) · [Offline API contract semantics](https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/api-contracts.md)

**Evidence model.** The bundle schema groups artifact, provider, environment,
scenario, capture and unresolved-question records with their evidence. The source
distinguishes strict sealed in-process structures from detachable exports, checks
version admission, and has explicit errors for duplicate IDs and noncanonical
bundles. Content identity serves version alignment, replay and integrity. It
does not establish truth or authorization. REA's guidance suggests composable
primitives, typed errors, and explicit resource ownership. Distill Anything adopts
those ideas in the local compiler's artifact manifest, dependency commitments,
typed refusal and explicit scope. It uses canonical Python JSON and its own
schema. It does not claim REA bundle compatibility. [Bundle implementation](https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/src/domain/evidenceBundle.ts) · [Tool contract guidance](https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/development/tool-design.md)

**Verification maturity.** The upstream readiness check documents two distinct
lanes. One observes public static-analysis journeys and selected CLI/MCP identity
parity. The other tests a synthetic report evaluator for deterministic output,
tampering and stale input. In that check the fixture applications do not execute,
native MCP parity is outside scope, and the evaluator does not independently
observe events supplied to it. This is a concrete precedent for stating the
boundary of each verifier. Distill Anything mirrors the distinction by keeping
transport checks, evaluator mutation tests, and case acceptance separate.
[Readiness test contract and limits](https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/development/reconstruction-readiness.md)

**Integration decision.** REA could supply provenance for a future,
independently authorized read-only inventory adapter. An adapter would need to
pin its evidence format, whitelist fields, carry source coverage and map partial
results to unsupported/inconclusive. The first repository workload uses supplied
JSON inventory records. It exercises provenance and normalization without
depending on an installed provider or access to a target.

## rust-anything

**Architecture.** The Rust CLI follows analyze/profile → bridge → record →
candidate port → diff/gate → enable. The unit path uses generated language
bindings and a recorded authority. The whole-app path can keep the original
behind a front door while responsibility shifts one unit at a time. Exit codes,
stdout, stderr, output files, requests and selected side effects are observable
parts of behavior, depending on the configured lane. Clock/random pinning is
implementation-dependent. Some argument types cannot be captured from a test
run and some language lanes stop before in-place activation. This argues for
explicit supported domains, bridge overhead in timing, and per-backend
capability matrices. [Pipeline and language table](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/README.md#how-it-works) · [Product decisions](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/DECISIONS.md)

**Gate and rollback.** The implementation layers behavior replay with build,
format, lint, dependency, stub, recorded-answer and runtime guard checks. The
unit activation preflight also checks recording/coverage constraints, with
force overrides recorded in the upstream audit data. TS/JS and Python
activation can insert a removable loader block and route to the old path if
configured or if the module is unavailable. Distill Anything keeps a rollback
reference and the original manifest embedded, avoids edits to the original
workflow and logs fallback attempts. Its pure runtime has no side effects
to reconcile. Adding effectful workflows will require independent state
witnesses and idempotency semantics before enabling retry or fallback. [Gate source](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/gate.rs) · [Activation source](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/enable.rs)

**How strong are the results?** The upstream status explicitly separates real
projects from author fixtures. Its CPython colorsys example reports 2,400
matches and Go path reports 2,642. Those historical runs precede several latest
gate checks. The ESLint report discloses an already-matching case selection
and fallback in its front door. Prettier reports gate coverage on wrapper
crates while dependency crate bodies are outside some scanners. Separately,
the held-out scorer checks caller fingerprints, replays against a pristine
original, and probes actual entry into the Rust library. A behavioral success
can otherwise conceal unchanged delegation. For Distill Anything, proof that
a candidate ran is separate from agreement, absolute quality, and economics.
The independent label also prevents rewarding two implementations that make
the same mistake. [Evidence status](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/docs/STATUS.md) · [Real examples](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/docs/real-world.md) · [Held-out scoring code](https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/evals/score.py)

**Integration decision.** The reusable pattern is paired execution with
baseline retention and auditable rollout. A Rust or WASM target remains a
future backend behind the same evaluator. A credible comparison must measure
boundary marshaling, cold start, deployment burden, p95 and maintenance
against the fastest simple implementation.

## Craft Anything

**Architecture.** The Rust workspace shares an engine among a desktop workbench,
headless CLI and MCP. The product separates target study, agent-assisted build,
comparison and preview. Tool evidence supports higher-level review while
retaining its inputs, confidence, limits and authority. The CLI and MCP share
capabilities, but session-dependent tasks can differ in practice. For instance,
the upstream audit explains why separate one-shot commands cannot share a
persistent browser session. Distill Anything uses a stateless artifact API and
deliberately limits MCP to explicit supplied data. [Product workflow](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/README.md) · [Tool status and session limits](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/docs/tool-status.md)

**Observation model.** The evidence crate distinguishes reported observations,
deterministic derivations and inferences. It associates an artifact or target
with environment, tool operation, limitations, coverage, result locations,
and independently resolvable unknowns. Evidence identifiers derive from canonical
JSON. A later judgment should link to an observation without changing it.
Distill Anything applies this by separating the trace, compiler report,
benchmark rows, and decision. The trace says which declared operations ran.
The compiler receipt records the implementation change. The evaluator says how
the resulting execution scored on a specific set of labels.
[Evidence record source](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/evidence/src/lib.rs) · [Canonical encoding](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/evidence/src/canonical.rs)

**Authority boundary and maturity.** The Clean room policy uses an explicit
allowlist for the project tools. Deep access is a different mode. The upstream
README distinguishes that policy boundary from OS-level isolation for an
external coding agent. Its audit differentiates real-input, partial,
unverified and newly tested tools. Evidence for one engine, provider or
platform cannot establish every other configuration. Distill Anything excludes
arbitrary commands, external processes, credential-bearing clients and input
paths from its runtime IR. Its reference package likewise offers zero automatic
deployment. [Clean-room policy source](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/engine/src/clean_room.rs) · [Status and known limits](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/docs/STATUS.md)

**Integration decision.** Use the product pattern of evidence-driven progress
and a reviewable artifact. An optional observation importer would need to
carry original authority, data rights, limits and operation identity.
The project treats its artwork and trademarks separately from the license on
code. There are no bundled Craft assets. [Licensing and attribution](https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/README.md#license-and-credits)

## Adjacent primary research

| Work | What it contributes | Comparison for a future real workload |
| --- | --- | --- |
| DSPy | Programs with declarative LM modules and compiler-driven optimization against a metric | Prompt and demonstration optimization on the same original workflow and evaluator. [ICLR paper](https://arxiv.org/abs/2310.03714) |
| GEPA | Reflective prompt improvements from execution evidence and Pareto selection | Budget-matched reflective prompt optimization on development and regression cases. [Paper](https://arxiv.org/abs/2507.19457) |
| FrugalGPT | Prediction cascades and selective escalation to improve cost/quality | A calibrated smaller-model tier with identical coverage accounting and paid fallback. [Paper](https://arxiv.org/abs/2305.05176) |
| LLMCompiler | Dependency-aware parallel function execution | Parallel execution of independent calls and end-to-end wall-clock measurements under fixed concurrency. [ICML paper](https://proceedings.mlr.press/v235/kim24y.html) |

## Design implications

1. Use task acceptance as the common outcome. A match against the teacher is
   differential evidence. A caller-owned label assesses absolute quality.
2. Compare against the strongest viable simple control. The measured preview's
   direct implementations already outperform the produced workflow in each
   family. A general compiler would have to earn adoption through portability,
   better results on richer workflows, or lower verified authoring and
   maintenance effort.
3. Keep fallbacks visible and charged. An original implementation can make
   overall service quality look healthy while rescuing a weak candidate.
   Report candidate-only outcomes and fallback frequency alongside routed
   outcomes.
4. Keep feature scope pinned per workload. Record input source, split authority,
   observed effects, evaluator identity, and attempt economics. A new workload
   or target backend reopens qualification.
5. A benchmark with serialized local calls is useful for testing transformations
   and understanding sources of CPU time. A live provider baseline and a
   cost ledger tied to real cases are necessary to measure economic value.

This audit supports a design choice. It does not establish a novelty claim or
measured superiority over any of the source projects.
