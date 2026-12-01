# Run a workflow on a stream

Use `run-batch` to replay a compiled artifact on UTF-8 JSON Lines. Each
line contains one JSON string. For a workflow that parses JSON objects,
use `--input-format raw` to read an existing JSONL export directly.

```sh
printf '%s\n' '"  HIGH  "' '"normal"' |
  distill-workflows run-batch artifact.json
```

Read from a file and retain an ordered result file with a trusted artifact
pin and original trace check.

```sh
distill-workflows run-batch artifact.json inputs.jsonl \
  --artifact-sha256 "$ARTIFACT_SHA256" --trace trace.json -o results.jsonl
```

## Read webhook exports and text logs

```sh
distill-workflows run-batch artifact.json webhook-events.jsonl \
  --input-format raw -o results.jsonl
```

Raw mode passes each physical UTF-8 line to the workflow as text. It
removes an LF or CRLF delimiter and preserves every other character,
including spaces and quotes. A blank line supplies an empty string. For
a JSON-object workflow, the workflow itself validates that each line is
a JSON object, so malformed or unsupported events still receive ordered
refusal records. Multiline JSON documents require one object per physical
line before running the batch. The Rust worker and existing batch
comparison receipts use the default `json-string` input format.

The raw and default formats produced byte-identical CLI output and matched
all 512 expected branch names on a replay of the existing GH Archive
sample. [Sample selection and replay evidence](webhook-benchmark.md#raw-input-replay)

## Compare two workflow versions

Replay the current artifact and a proposed replacement on the same file.
For raw webhook exports, use:

```sh
distill-workflows compare-workflows current.json candidate.json events.jsonl \
  --input-format raw --baseline-sha256 "$CURRENT_SHA256" \
  --candidate-sha256 "$CANDIDATE_SHA256" --input-sha256 "$LOG_SHA256" -o comparison.json
```

The command uses the same input and output limits as `run-batch`. It compares
canonical values with their JSON types, status, reason, and fallback flag.
The report includes counts by status transition, the first differing line,
and both artifact hashes. `changed_rows_by_component` shows whether changes
affected status, value, reason, or fallback. One row can count toward more
than one component. `first_changed_line_by_component` points to the first
line to inspect locally for each component and uses `null` when it never
changed. The report omits payloads, output values, and reason text. Without
an input filename it reads standard input. Supply `--baseline-trace` or
`--candidate-trace` to verify an original trace commitment.

To reproduce a comparison on the same file, supply its raw byte hash
with `--input-sha256`. The command hashes the stream as it reads it,
including line endings and any bytes discarded from oversized lines.
A mismatch exits 2 before writing a report. The report includes the input
hash only when supplied. Keep hashes of private or guessable logs local.

Exit code 0 means every output row matched, 4 means at least one differed,
and 3 means no rows were supplied. Check the successful outcome counts as
well as the parity count. Equal behaviors can still share the same mistake,
so replay independently labeled cases before accepting a release.

In a 384-row local migration rehearsal using webhook payloads derived from
GH Archive, removing legacy selectors changed 128 formerly successful rows
to inconclusive. The report flagged changes to status, value, and reason on
those rows and no change to fallback. Comparing the two separately generated
`run-batch` files reproduced the counts and first changed lines. This
rehearsal checks migration diagnostics on known inputs.

## Output and errors

The command verifies and prepares the artifact once. Each output line contains
the 1-based physical input `line`, `status`, `value`, `reason`, and `fallback`.
Records stay in input order. Malformed UTF-8 and records outside the byte
budget produce an inconclusive result and allow later lines to run. In
the default JSON-string format, blank lines, invalid JSON, and non-string
values are refused. A final input line can omit the newline in either mode.

Decoded inputs use the workflow's 65,536 UTF-8 byte limit. A JSONL wire
record may use up to 393,220 bytes, which accommodates escaped input and
CRLF. Each output record may use up to 2,000,000 bytes including its newline.
Larger outputs return a controlled inconclusive result.

Standard output flushes after each result for downstream consumers. With
`-o`, the command stages all results and publishes the file at end of input.
An I/O failure or interrupt before publication leaves the destination absent.
The command opens only explicitly selected files and preserves any existing
destination. A completed batch with refused rows still publishes its results.

| Exit | Meaning |
| --- | --- |
| 0 | All records completed, or the stream was empty |
| 2 | Invalid artifact, commitment, request, or I/O failure |
| 3 | The stream completed with at least one inconclusive record |
| 130 | Interrupted |

Use the SDK's `prepare_artifact` when you need to supply inputs directly in
Python. The [authoring guide](workflow-authoring.md) shows how to create,
inspect, trace, and compile an artifact.

Use the [optional Rust worker](rust-accelerator.md) to compare file-backed
batch speed for the supported line normalization workflow.
