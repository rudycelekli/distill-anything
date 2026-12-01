# Run a workflow on a stream

Use `run-batch` to replay a compiled artifact on UTF-8 JSON Lines. Each
line contains one JSON string. For a workflow that parses JSON objects,
encode each object as a string on the wire.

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

The command verifies and prepares the artifact once. Each output line contains
the 1-based physical input `line`, `status`, `value`, `reason`, and `fallback`.
Records stay in input order. Malformed UTF-8, invalid JSON, non-string inputs,
and records outside the byte budget produce an inconclusive result and allow
later lines to run. Blank lines count as invalid records. A final input line
without a newline is accepted if its JSON is valid.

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
