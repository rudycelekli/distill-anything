# Authoring a workflow

A Distill workflow is a JSON document for a typed, ordered graph. Nodes
receive earlier results and each node executes in declaration order.
Start with the [ticket priority example](../examples/workflows/ticket.workflow.json).

## Validate in an editor

Use the [workflow v1 schema](../schemas/workflow-v1.schema.json) to validate
document shape and get operation suggestions. If your editor supports file
associations, associate the schema with `*.workflow.json`. You can also save
it from the installed CLI.

```sh
distill-workflows schema -o workflow-v1.schema.json
```

The [JSON Schema draft 2020-12 format](https://json-schema.org/draft/2020-12)
describes valid fields and array shapes. The Distill validator additionally
checks backward references, type compatibility, and bundle arity.
Validation errors name the failing field using a JSON Pointer, such as
`/nodes/2/args/0`.

## Inspect and replay

From a checkout, these commands inspect an example, capture its development
trace, and run the compiled version. Each output command needs a new file.

```sh
distill-workflows inspect examples/workflows/ticket.workflow.json
distill-workflows trace examples/workflows/ticket.workflow.json \
  examples/workflows/ticket.input.json -o ticket.trace.json
distill-workflows inspect examples/workflows/ticket.workflow.json --trace ticket.trace.json
distill-workflows compile examples/workflows/ticket.workflow.json \
  --trace ticket.trace.json -o ticket.artifact.json
distill-workflows run ticket.artifact.json examples/workflows/ticket.input.json
```

Inspection reports input and output types, dependencies, and the transformations
eligible under the supplied evidence. `trace_status: "required"` means at
least one node needs a matching successful trace for extraction. In that case,
the output includes a clearly marked hypothetical plan, separate from the
plan the compiler can apply without extraction. A provided trace is checked
against the declared graph and its operation and result commitments.

`on_output_path` describes data dependence. Nodes outside that path can still
enforce checks and fail. Inspection executes no nodes and emits no artifact.
Performance and acceptance depend on measured paired outcomes.

## Extract text from a webhook

Use `json_text_at` when a field is nested inside an object or array. For
example, `/payload/tickets/0/priority` selects the first ticket's priority.
Use `~1` for a slash in an object key and `~0` for a literal tilde. Array
indices are zero-based and use canonical decimal notation. Empty string
values are valid. Missing paths are inconclusive unless the operation's
`config` contains a second string as a default. A present non-string value
or invalid traversal remains inconclusive.
[JSON Pointer specification](https://www.rfc-editor.org/rfc/rfc6901.html)

The [ticket webhook example](../examples/workflows/ticket-webhook.workflow.json)
parses the input, selects its priority, and normalizes the result. Its
operations are already pure. Run these commands from a checkout to capture
a development trace, then compile and verify the artifact. This pure
workflow does not bind the development trace to the compiled artifact.

```sh
distill-workflows trace examples/workflows/ticket-webhook.workflow.json \
  examples/workflows/ticket-webhook.input.json -o webhook.trace.json
distill-workflows compile examples/workflows/ticket-webhook.workflow.json -o webhook.artifact.json
distill-workflows verify webhook.artifact.json
distill-workflows run webhook.artifact.json examples/workflows/ticket-webhook.input.json
distill-workflows run-batch webhook.artifact.json examples/workflows/ticket-webhook.input.json
```

The example input is one JSON Lines record. The batch command returns the
same normalized value, `"high"`. Each additional line supplies another
payload. [JSON Lines input and output](batch.md)

## Bring your own webhook

Export an editable spec with `distill-workflows init-webhook -o my-spec.json`.
Edit its name, field mapping, and examples, then run:

```sh
distill-workflows scaffold-webhook my-spec.json --output-dir ./my-workflow
distill-workflows verify my-workflow/artifact.json
distill-workflows run-batch my-workflow/artifact.json my-workflow/inputs.jsonl
```

For editor completion and shape checks, save the
[webhook scaffold schema](../schemas/webhook-scaffold-v1.schema.json)
with `distill-workflows schema --webhook -o webhook-schema.json` and
associate it with your spec filename in your editor. The CLI additionally
checks unique example IDs, matching output keys and types, UTF-8 byte
budgets, and the compiled operation budget.

To find selectors in a local sample, run
`distill-workflows inspect-webhook sample.json`. Copy a `pointer` and
`type` into your field mapping and add a `steps` array. The command lists
text, integer, and boolean leaves using escaped pointers and zero-based
array positions. It reports up to 1,000 selectors and sets `truncated`
if more are available. Use multiple representative samples to check
which paths can be absent. The command includes object keys, so treat
the output as private if your inputs are private.

Run `distill-workflows profile-webhook my-spec.json sample.jsonl` to count
how your mapping behaves across a raw JSON Lines sample. Use `"examples": []`
if you are still choosing development cases. Each valid JSON object counts
toward either `ready` (all selectors resolve or default) or `blocked`.
Each selector counts present matches, defaults, missing paths with no
default, and incompatible values or traversal. Invalid, non-object, and
oversized input rows count separately. The report includes workflow and
output field names and omits payload values. A mixed or empty profile exits
with code 3 and still writes the report. Use these counts to choose cases
to label. The profiler measures selector coverage before normalization and
does not check expected outputs.

The spec has `version: 1`, a workflow `name` in lowercase snake case,
`fields`, and `examples`. Each field names an output key and declares a
non-root JSON `pointer` and an ordered `steps` array. Supported steps are
`strip`, `lower`, `nfc`, and `line_endings`. Use an empty array to preserve
the extracted text. A selector can also declare a text `default` of up to
128 characters, including an empty string. The default is used when an
object key is absent or a canonical array index is out of range. The same
normalization steps apply to extracted text and defaults. Present nulls,
non-text values, and traversal through a scalar still produce an
inconclusive result.

Add `"type": "integer"` or `"type": "boolean"` to preserve those JSON
types. Use `"steps": []` for these selectors. A boolean is distinct from
an integer, and an integer is distinct from a string or a decimal value.
Supply an optional `default` of the same JSON type to handle missing
values. For example, a pull request's missing draft flag can default to
`false`.

```json
{"pointer": "/pull_request/draft", "type": "boolean", "steps": [], "default": false}
```

In an exported workflow, boolean and integer defaults appear as literal
strings in `config`. Their canonical spelling can be up to 128 characters.
Deploy the runtime from the same or a newer release when using these defaults.
Present nulls, wrong types, and invalid traversal produce an inconclusive
result even when a default is supplied.
[Typed pull-request template](../distillanything/webhook-template.json)

During a schema migration, list older paths in `aliases`, in priority
order. The workflow tries the primary `pointer` first. An absent object
key or out-of-range array index lets it try the next path. A present value
of the wrong type, a null, or invalid traversal stops the selector with an
inconclusive outcome. If every path is absent, the selector uses its
default when supplied. The workflow applies the same normalization steps
regardless of which path supplies the value.

```json
{"pointer": "/pull_request/draft", "aliases": ["/is_draft"], "type": "boolean", "steps": [], "default": false}
```

Use up to 15 distinct aliases per field. The profiler counts a match at
any supplied path as `matched`. For fields with aliases, `matched_by_path`
reports which path supplied each match, in order from the primary path
through the listed aliases. The counts describe each field even when a
different field blocks the row. Defaults and incompatible values have
their own counters. Deploy a runtime that supports aliases
when loading artifacts generated with this option.

Before removing an alias, profile the proposed mapping over the same
representative log and replay saved labels with `check-suite`. The path
counts describe the sampled inputs. Include expected refusals in the
saved labels so changes to incompatible paths are checked too.
Use [`compare-workflows`](batch.md#compare-two-workflow-versions) to
compare the two artifacts over the full local log.

Add `--alias-conflicts` to inspect paths after the winner. For each path,
`conflicting_by_path` counts different values after the configured
normalization, and `shadowed_incompatible_by_path` counts values and
traversals that would be refused if selected. Both arrays follow the
same order as `matched_by_path`. These diagnostics omit values and leave
the profile's readiness counts and exit code governed by the actual
selector result.

Each example supplies a unique `id`, an `input` object or raw JSON text,
and an `expected` record with the declared type for every output key. Set
`expected` to `null` to check an inconclusive result, such as a missing
field or malformed JSON. Include at least one successful example.

All cases must match in both the original and compiled runtimes before
export. A mismatch exits with code 4 and names the failing cases and
differing output fields without printing payloads or values. Invalid specs
exit with code 2 and report a JSON Pointer to the invalid member, such as
`/fields/draft/default` or `/examples/1/expected/number`. The MCP
`prepare_webhook` tool returns the same pointer. The `--summary` flag
suppresses pointers so spec member names stay local. An export creates a
new directory
with `workflow.json`, `artifact.json`, `checks.json`, `inputs.jsonl`,
and `suite.json`. The sample batch above exits with code 3 because its
third row is an expected refusal. Keep exported inputs and labels private
when they contain private data. Use separately controlled examples for
holdout evaluation. Scaffold checks cover development examples only.

Use `--summary` to emit counts and the overall verdict without case or
field names, input or output values, or artifact hashes. The export still
contains the detailed check report. [Developer trial](developer-trial.md)

To run the artifact over an existing log with one webhook object per line:

```sh
distill-workflows run-batch my-workflow/artifact.json webhook-events.jsonl \
  --input-format raw -o results.jsonl
```

## Check changes against your original examples

Edit the exported `workflow.json` and compile it to a new artifact. Keep
the original `suite.json` as the expected behavior for a regression check.

```sh
distill-workflows compile my-workflow/workflow.json -o revised.artifact.json
distill-workflows check-suite revised.artifact.json my-workflow/suite.json
```

`check-suite` runs the verified artifact once per label and checks the
exact output or expected refusal. It exits 0 for a complete match, 4 for
a mismatch, and 2 for invalid evidence. The report includes case IDs,
statuses, and fallback use. It omits input and expected values. To pin
the inputs in CI, pass `--artifact-sha256` and `--suite-sha256`. Use
`--trace` when you want to verify the original extraction trace as well.
Use `--summary` for a count of examples, matched outputs and matched
refusals without case IDs or hashes. The optional MCP `check_suite` tool
returns the same summary for a supplied artifact and label suite.
Keep separately controlled holdouts for [qualification](qualification.md).
