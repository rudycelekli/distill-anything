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
workflow against the predefined status and value for every example. It
exports those labels as `suite.json` for `check-suite` and `trial-report`. The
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

`distill-workflows check-recipe FILE` checks one standalone recipe object
before you add it to the catalog. It compares original and compiled
outcomes against every label. Pass `--output-dir DIR` to export a passing
recipe for replay. Exit code 4 signals a label mismatch, and code 2
signals an invalid recipe or I/O error.

## Use recipes from an agent

Install the checkout with `python -m pip install '.[mcp]'`. Start the
server as a local stdio MCP connection using the same Python interpreter.

```sh
python -m distillanything.mcp_server
```

1. Call `list_recipes` to pick a recipe.
2. Call `prepare_recipe` with its `name`. A matching report includes the
   compiled `artifact` and its `artifact_sha256`. A mismatch withholds the
   artifact.
3. Pass both fields to `run_artifact` with your `input_text`. For a nested
   webhook, supply the serialized JSON as a string. The server verifies the
   artifact against the expected SHA-256 and returns the structured outcome.
   To replay the recipe's labels, pass its `artifact` and `suite` to
   `check_suite`.

These calls work with bundled recipes and caller-supplied in-memory data.
Use the example checks as a starting point for an evaluation on your own
representative inputs. [Qualification](qualification.md)

### Prepare a custom webhook from an agent

1. Call `get_webhook_template` to get the editable spec.
2. Pass a serialized webhook body as `input_text` to `inspect_webhook` to
   discover usable typed selectors. Adapt the field map and label representative
   examples.
3. Call `profile_webhook` with the edited `spec` and raw `input_jsonl` to check
   which selectors resolve across a batch. Set `alias_conflicts` to `true` to
   count shadowed aliases with different values. Review the counts when the
   status is `inconclusive` because some rows were blocked or the batch was empty.
   Inspection and profiling reports omit payload values. The profiling request
   is limited to 2,000,000 bytes across the encoded spec and JSON Lines text.
4. Pass the edited `spec` to `prepare_webhook`.
5. If the report says `match`, pass its `artifact` and `artifact_sha256` to
   `run_artifact`. Supply a serialized webhook body as `input_text`. The
   artifact manifest also contains the editable original workflow.

Compilation and checks use the same field types and expected-refusal rules
as the CLI. The server keeps preparation in memory. Mismatched examples
return check details while withholding the artifact.
[Spec format](workflow-authoring.md#bring-your-own-webhook)

### Replay saved labels from an agent

Call `check_suite` with an `artifact` and a `suite`, such as the JSON
objects in the files exported by `scaffold-webhook`. Pass `artifact_sha256`
and `suite_sha256` when you have trusted commitments. The tool matches
exact typed outputs and expected refusals and returns counts without case
IDs, values, or hashes. The combined encoded artifact and suite limit is
2,000,000 bytes. [Regression checks](workflow-authoring.md#check-changes-against-your-original-examples)
