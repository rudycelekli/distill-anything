# Workflow recipes

Use the checkout CLI with Python 3.11 or newer. No credentials or additional
runtime dependencies are required.

| Recipe | Task | Example result |
| --- | --- | --- |
| `webhook-priority` | Normalize a priority at a nested JSON path | `"high"` |
| `normalize-lines` | Normalize CRLF and CR and trim the result | A cleaned string with LF separators |
| `repository-inventory` | Normalize a language label and retain an entrypoint | `{"entrypoint":"src/main.py","language":"python"}` |

```sh
python -m pip install .
distill-workflows catalog --format text
distill-workflows try webhook-priority --output-dir webhook-example --format text
distill-workflows run-batch webhook-example/artifact.json webhook-example/inputs.jsonl
```

Use a new output directory. `try` checks both the original and compiled
workflow against the predefined status and value for every example. The
webhook batch returns exit 3 because the input includes two deliberate
refusals. Its output includes all three rows.

Use `--format json` for structured output and `-o` to save that report to a
new file. Customize `workflow.json` and compile it to a new artifact before
running it on another input. [Authoring guide](workflow-authoring.md)
· [Batch input and output](batch.md)

Recipe entries live in `distillanything/recipes.json`. Each entry has
`name`, `summary`, a v1 `workflow`, and `cases`. Each case declares its
`name`, raw workflow `input` string, and an `expected` object with
`status` and `value`. Include authored edge cases for unsupported inputs.
Compare performance on representative workloads before making a speed
claim. [Contribution guide](../CONTRIBUTING.md)
