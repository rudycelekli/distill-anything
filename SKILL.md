---
name: distill-anything
description: Compile a bounded pure-data workflow and validate it against paired independent labels with Distill Anything.
---

# Distill Anything

Run `python -m distillanything --help`. Read the workflow contract in
[docs/architecture.md](docs/architecture.md) before authoring a workflow.

Start with `distill catalog --format json` to find a packaged recipe.
Use `distill try RECIPE --output-dir DIR` to check its expected outputs
and export an editable workflow with a compiled artifact and JSONL inputs.
The example results describe the included synthetic cases.
For your own JSON payloads and expected records, use
`distill init-webhook -o SPEC` to export an editable example and
`distill scaffold-webhook SPEC --output-dir DIR` with a
[field mapping and labeled examples](docs/workflow-authoring.md#bring-your-own-webhook).

1. Define allowed inputs, mandatory invariants, unsupported cases and a
   customer-owned label set. Freeze cases and evaluator versions before
   optimizing. Use only authorized values during capture.
2. Capture a development input with `distill trace WORKFLOW INPUT -o TRACE`.
   Input files contain a JSON string. The trace stores hashes, including
   hashes that may identify low-entropy values.
3. Compile with `distill compile WORKFLOW --trace TRACE -o ARTIFACT`.
   Keep the manifest and original workflow for rollback.
4. Use `distill check-suite ARTIFACT SUITE` to check saved exact labels
   after a workflow change.
   Run `distill evaluate ARTIFACT SUITE --trace TRACE -o REPORT`. Exit codes 3
   and 4 signal inconclusive and rejected evidence. Seek independent review
   and cost records before accepting an artifact. Use
   `distill cost-template REPORT --report-sha256 HASH -o OBSERVATIONS`
   to bind a blank cost worksheet to a reviewer-pinned paired report.
5. Run immutable artifacts locally with `distill run ARTIFACT INPUT`.
   Use `distill rollback ARTIFACT INPUT` to execute the original workflow.

The stdio MCP server exposes `list_recipes`, `prepare_recipe`,
`validate_workflow`, and `run_artifact`. Pass the returned artifact and
SHA-256 from a matching recipe report to `run_artifact` with your input.
For custom webhooks, call `get_webhook_template` and use `inspect_webhook`
to find typed selectors. Use `profile_webhook` to check selector coverage
over JSON Lines before passing your edited spec to `prepare_webhook`.
The CLI exposes capture, compile, evaluate and ledger accounting.
