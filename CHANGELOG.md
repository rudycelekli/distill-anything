# Changelog

## 0.5.0a6 (unreleased)

- Record commit provenance for developer trials installed from an exact GitHub source archive.

- Freeze the selected direct baseline from a pinned development receipt and verify the winning source during evaluation.

- Select the lowest-p95 eligible reviewer reference on pinned development labels before freezing a holdout.

- Audit shared repository or customer IDs across held-out JSON workflows using a reviewer-selected pointer.

- Bind a clear JSON group audit and the exact development suite to protected freeze and evaluation.

- Audit development and protected suites for equivalent JSON objects before freezing a holdout.

- Report missing and illustrative cost evidence by arm and category without disclosing case identifiers or amounts.

- Report the planned volume required for positive savings and six-month payback in each sensitivity scenario.

- Export label suites with recipe artifacts so developers can recheck their own text and JSON examples.

- Replay saved label suites through MCP and request aggregate regression results from the CLI.

- Export reviewer-approved p95 latency for protected cohorts with at least twenty clusters.

- Apply pinned evidence of zero per-attempt cost by arm and category when creating cost worksheets.

- Show which parts of a batch result changed during workflow comparisons, with the first affected line for each part.

- Draft a webhook spec from a local sample and explicitly selected fields, with the expected output left for the developer to label.

- Inspect and profile webhook samples through the optional MCP server.

- Pin the exact raw input bytes used in a workflow comparison.

- Verify one exact release candidate wheel across the supported Python and OS matrix.

- Compare exact outcomes from two workflow artifacts on the same JSONL stream.

- Detect conflicting or incompatible paths hidden by webhook alias precedence.

- Verify distribution bytes and PyPI publisher signatures against an exact published release.

- Report which webhook aliases are still in use across a sampled JSONL log.

- Time baseline calls without outcome validation and verify the reference file type after opening.

- Reproduce both release distribution files byte for byte on the same build environment.

- Populate execution and verification cost observations from pinned timing rates.

- Report supported and refusal latency separately and require supported
  cases to meet the qualification latency gates.

- Reject duplicate protected inputs assigned to separate splits or clusters.

- Verify an exported webhook workflow and print a shareable developer trial report.

- Support ordered webhook field aliases for schema migrations.

- Point to invalid webhook spec members in CLI and MCP diagnostics.

- Profile webhook mappings across unlabeled JSON Lines with aggregate counts
  for present, defaulted, missing, and incompatible fields.

- List selectable webhook paths and types with `inspect-webhook`.

- Allow exact integer and boolean defaults for missing webhook values.

- Export a webhook scaffold JSON Schema for editor completion and
  structural validation with `schema --webhook`.

- Validate standalone contributor recipes with `check-recipe` before
  adding them to the packaged catalog.

- Prepare verified webhook artifacts from caller-supplied examples through
  the in-memory MCP server.

- Export a formatted webhook template from an installed wheel with
  `init-webhook`, and start the developer trial without a local checkout.

- Preserve selected JSON integers and booleans alongside text in
  generated webhook workflows.

- Suppress public holdout cohorts with fewer than ten distinct clusters
  and keep the overall evaluation verdict in the private report.

- Recheck edited, recompiled workflows against saved exact labels with
  `check-suite`, using exit codes suitable for CI.

- Add a developer trial and `scaffold-webhook --summary` for sharing check
  counts without workflow, field, or case identifiers.

- Verify that the release checksum manifest covers both upload files, and
  exercise the installed webhook workflow and saved suite before publishing
  to PyPI. Verify that the source archive reproduces the wheel on Linux,
  macOS, and Windows.

- Generate a pinned cost observations worksheet with `cost-template`,
  leaving unmeasured amounts explicitly unknown.

- Allow explicit text defaults for absent webhook fields and array entries
  while preserving refusals for wrong types and invalid JSON.

- Run compiled workflows directly on webhook JSONL or plain-text streams
  with `run-batch --input-format raw`.

- Generate an editable JSON-to-record workflow with `scaffold-webhook`,
  check exact caller-supplied examples, and export a replayable development suite.

- Replay a matching Python/Rust comparison receipt with
  `verify-batch-receipt` to check its file identities and exact outputs.

- Discover and prepare packaged recipes over MCP and replay them with an
  optional expected artifact SHA-256.

- Add an offline catalog of workflow recipes, exact example checks, and
  editable workflow export.

- Add `compare-batch` to time Python and Rust CLI runs on a user's JSONL file
  while requiring identical outputs and exit codes.

- Reuse a thread-local strict JSON decoder for text and skip scalar depth
  traversal while preserving the same refusal boundary.
- Add `run-batch --rust-binary` for optional Rust acceleration of verified
  line-normalization workflows. Preserve the canonical JSONL output,
  per-record refusals, and atomic file publication.

## 0.5.0a5

- Extract nested text with `json_text_at` using JSON Pointer escapes and
  zero-based array indexing. Missing paths and non-text values are inconclusive.
- Prepare single-node text workflows without allocating a value-slot list
  per input. Avoid UTF-8 encoding when a bounded input is entirely ASCII.

## 0.5.0a4

- Add `run-batch` for ordered, bounded JSON Lines throughput from stdin or a file.
- Keep artifact verification outside the per-record loop. Publish file output
  atomically and preserve completed results when individual records are refused.

## 0.5.0a3

- Add a JSON Schema for editors and an annotated workflow example.
- Add read-only inspection of workflow dependencies and compiler pass eligibility.
- Include a JSON Pointer for invalid workflow fields and references.

## 0.5.0a2

- Present a compact demo table at a terminal and preserve JSON for pipelines.
- Save a standalone HTML report with holdout matches, local timing, and
  example outputs alongside replayable demo artifacts.

## 0.5.0a1

- Package the offline three-workload demo in the wheel and expose it as
  `distill-workflows demo`. Keep `distill` for existing local users.
- Distribute the workflow compiler under the distinct package name
  `distill-anything-workflows`.
- Add a manual Trusted Publishing workflow for verified GitHub release files.

## 0.4.0

- Run a reviewer-approved direct baseline from the custody CLI. The evaluator
  checks the file's raw-byte hash before executing the reviewed snapshot.
- Pin the Python runtime and Unicode data version alongside new reviewer locks.

## 0.3.0

- Add a dependency-free, exact JSON oracle for reviewer-controlled evaluation.
  Verify Anything remains an optional pinned adapter.
- Add a public rehearsal that exercises custody, paired direct execution,
  cost evidence ingestion, a qualification decision, and aggregate export.
- Run the rehearsal on the supported CI platforms and verify installed wheel
  entry points outside the source checkout.

## 0.2 series

- Added compiler lineage replay, artifact and trace commitments, paired
  cost qualification, commercial sensitivity, and drift detection.
- Added an internal reviewer workflow with private locks, a pinned direct
  reference, cost receipts, qualification, and disclosure-reviewed aggregates.
- Published public workload and externally seeded NFC reports. Direct CPython
  remained the better choice for the measured NFC workload.
