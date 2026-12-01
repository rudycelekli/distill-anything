# Distill Anything

Compile a bounded workflow, run it against the original on the same inputs, and
measure cost per accepted outcome. Distill Anything is a local Python research
prototype for deterministic workflow optimization, with zero runtime dependencies
for its CLI and SDK.

## Install the alpha

Use Python 3.11 or newer. Install the wheel directly from GitHub and run the
packaged demo. It uses synthetic data and runs offline.

```sh
python -m pip install "https://github.com/rudycelekli/distill-anything/releases/download/v0.5.0a5/distill_anything_workflows-0.5.0a5-py3-none-any.whl"
distill-workflows demo --output-dir ./distill-demo
```

The demo reports outcomes for three workflows and compares the compiled
candidate with the original and a direct Python implementation. With
`--output-dir`, open `report.html` for a standalone comparison and example
outputs. The interactive terminal shows a brief table,
while pipes receive JSON. Use `--format text` or `--format json` to choose.
Omit `--output-dir` to run without saving evidence files. The
[GitHub prerelease](https://github.com/rudycelekli/distill-anything/releases/tag/v0.5.0a5)
also provides the source distribution and SHA-256 checksums.

## Try it from a checkout

Requires Python 3.11 or newer. Run from the repository root.

```sh
python -m examples.benchmark artifacts/demo
python -m distillanything run \
  artifacts/demo/ticket_extraction/artifact.json \
  artifacts/demo/ticket_extraction/input.json
```

Install the `distill` command from the repository with `python -m pip install .`
or invoke `python -m distillanything` from the repository root.

The benchmark measures three synthetic families: ticket extraction, analysis
of supplied repository inventory records, and in-memory text normalization.
Each has an original interpreted workflow, a compiled candidate, two
intermediate ablations, a no-fallback variant, and a direct implementation.
Raw per-case timings and verdicts are retained. The direct implementation is
an important control for deciding whether the compiler is worth using.
Fixture suite results are exploratory. Promotion requires a separately
controlled holdout, independent verification, and measured fully loaded costs.

## Rehearse a review

```sh
python -m examples.reviewer artifacts/reviewer-rehearsal
```

The rehearsal pins an artifact and direct implementation, generates paired
oracle receipts, ingests timing-based cost observations, and exports aggregate
evidence. Its cases are synthetic and its cost record is incomplete by design.
For a real run, the [internal reviewer workflow](docs/holdout-custody.md)
can pin and run an approved direct reference from the CLI.

## Interfaces

| Command | Purpose |
| --- | --- |
| `schema` | Export the v1 JSON Schema for editors |
| `inspect WORKFLOW [--trace TRACE]` | Check graph types and preview compiler passes |
| `demo [--output-dir DIR]` | Run the packaged offline demonstration |
| `trace WORKFLOW INPUT` | Capture a typed, digest-only execution receipt |
| `compile WORKFLOW --trace TRACE` | Extract registered operations and apply deduplication and fusion |
| `verify ARTIFACT --trace TRACE` | Replay compiler lineage and validate a supplied trace |
| `digest FILE` | Create a canonical JSON commitment |
| `run ARTIFACT INPUT` | Execute a content-addressed workflow artifact |
| `run-batch ARTIFACT [INPUT]` | Stream ordered JSONL results from a single prepared artifact |
| `rollback ARTIFACT INPUT` | Execute the original workflow from the manifest |
| `evaluate ARTIFACT SUITE --trace TRACE` | Run paired evaluation on supplied labels |
| `economics LEDGER` | Include costs of accepted, rejected, and inconclusive attempts |
| `measure-costs REPORT OBSERVATIONS` | Attribute cost receipts to paired attempts |
| `sensitivity SCENARIO` | Stress monthly savings and payback |
| `qualify REPORT POLICY --policy-sha256 SHA` | Apply pinned acceptance thresholds and review |
| `drift PREVIOUS CURRENT PREVIOUS_POLICY CURRENT_POLICY` | Compare reviewed monitoring windows |

Add `-o PATH` to persist JSON to a new file. Input documents contain one JSON
string, including JSON-in-text for structured data workflows. Exit codes are
`0` for successful commands, `2` for request/IO errors, `3` for inconclusive
execution or evaluation, and `4` for rejected evaluation.

`python -m pip install '.[mcp]'` enables the optional stdio server at
`python -m distillanything.mcp_server`. Tools accept in-memory inputs only.
Use the same Python interpreter for installation and server launch.

## Development

```sh
python -m unittest discover -s tests -v
python -m examples.benchmark artifacts/reproduction
```

- [Changelog](CHANGELOG.md)
- [Running a workflow on a stream](docs/batch.md)
- [Authoring a workflow, including nested JSON inputs](docs/workflow-authoring.md)
- [Architecture and contracts](docs/architecture.md)
- [Externally sampled NFC holdout and direct baseline comparison](docs/unicode-nfc-holdout.md)
- [Public workload benchmark](docs/public-benchmark.md)
- [Measured results on SPDX, Unicode, and Python documentation](docs/public-workload-results.md)
- [Cross-platform runtime and JSONL throughput results](docs/runtime-results.md)
- [Independent reviewer and holdout custody](docs/holdout-custody.md)
- [Measuring fully loaded costs](docs/cost-measurement.md)
- [Qualification and economics](docs/qualification.md)
- [Verify Anything integration](docs/oracle.md)
- [Upstream research](docs/upstream-research.md)
- [Acceptance and release status](docs/acceptance.md)
- [Release verification and publishing](docs/releases.md)
- [Contributing](CONTRIBUTING.md)
- [MIT license](LICENSE)
