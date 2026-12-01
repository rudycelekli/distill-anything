# Distill Anything

Compile repeatable data workflows into replayable artifacts and measure
whether they are worth using. Distill Anything compares the compiled artifact,
the original workflow, and hand-written Python on the same inputs. The core
CLI and SDK run offline with zero runtime dependencies.

[Project status, measured results, and next milestones](docs/status.md)

## Install the alpha

Use Python 3.11 or newer. Install the alpha from PyPI and run the packaged
demo. It uses synthetic data and runs offline.

```sh
python -m pip install --pre distill-anything-workflows
distill-workflows demo --output-dir ./distill-demo
```

The demo reports outcomes for three workflows and compares the compiled
candidate with the original and a direct Python implementation. With
`--output-dir`, open `report.html` for a standalone comparison and example
outputs. The interactive terminal shows a brief table,
while pipes receive JSON. Use `--format text` or `--format json` to choose.
Omit `--output-dir` to run without saving evidence files. The
[PyPI project](https://pypi.org/project/distill-anything-workflows/) and
[GitHub prerelease](https://github.com/rudycelekli/distill-anything/releases/tag/v0.5.0a5)
provide the wheel and source distribution. GitHub also lists the release
checksums.

## Try a workflow of your own

The checkout CLI includes three offline recipes with expected outputs and
controlled refusal examples. Try one and export a starting point you can edit.

```sh
python -m pip install .
distill-workflows catalog
distill-workflows try webhook-priority --output-dir ./my-webhook
```

The exported directory contains an editable workflow, a verified artifact,
sample JSON Lines, and a check report. [Recipe guide](docs/recipes.md)

To start from your own webhook payloads, run
`distill-workflows inspect-webhook sample.json` to see extractable fields.
Choose the fields you need and provide example inputs and expected outputs.
The scaffold checks both runtimes and exports a workflow and development
suite when all examples match.
[Bring your own webhook](docs/workflow-authoring.md#bring-your-own-webhook)

Start by [extracting a field from a JSON webhook](docs/workflow-authoring.md#extract-text-from-a-webhook).
The walkthrough covers authoring, compilation, artifact verification, and running
the same artifact against a stream of inputs.

For high-volume JSONL line normalization, try the
[optional Rust accelerator](docs/rust-accelerator.md).
[Batch benchmarks](docs/rust-accelerator-results.md) ·
[Verify your own workflow in the developer trial](docs/developer-trial.md)

## Benchmark results

![Hosted Rust JSONL reached 3.34–5.29× Python engine throughput. On the public webhook holdout, in-process Rust reduced warm p95 by 68% and warm CPU per accepted output by 69% on the tested host. With process startup included, direct Python led at 1 and 32 records and Rust led at 128 and 256.](docs/assets/benchmark-impact.png)

[Hosted JSONL measurements](docs/rust-accelerator-results.md) ·
[Native webhook measurements](docs/webhook-native.md) ·
[Earlier Python-only webhook holdout](docs/webhook-benchmark.md)

The original, compiled, and direct Python implementations matched all 2,380
expected outcomes in the public SPDX, Unicode, and CPython documentation
suites. The compiled workflow's median latency was 18–30× lower than the
original workflow's. In the separate cross-platform runtime benchmark,
direct Python had lower prepared latency in all six comparisons. Both
reports include replay instructions and measurement limits.
[Public workload results](docs/public-workload-results.md) ·
[Cross-platform runtime results](docs/runtime-results.md) ·
[Public nested webhook holdout](docs/webhook-benchmark.md) ·
[Rust JSONL probe](docs/rust-line-probe.md)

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
| `schema [--webhook]` | Export an editor schema for a workflow or webhook spec |
| `inspect-webhook INPUT` | Find selectable fields in a local JSON object |
| `init-webhook [--sample INPUT --field NAME POINTER]` | Export an editable webhook spec or start from selected fields in a local sample |
| `profile-webhook SPEC [INPUT]` | Count selector outcomes across a local JSONL sample |
| `trial-report DIRECTORY` | Verify an exported workflow and report aggregate trial outcomes |
| `inspect WORKFLOW [--trace TRACE]` | Check graph types and preview compiler passes |
| `demo [--output-dir DIR]` | Run the packaged offline demonstration |
| `catalog` | List packaged workflow recipes |
| `try RECIPE [--output-dir DIR]` | Replay known examples and export an editable workflow |
| `check-recipe FILE [--output-dir DIR]` | Check a standalone recipe before contributing it |
| `init-webhook [-o SPEC]` | Export a packaged webhook spec you can edit |
| `scaffold-webhook SPEC [--output-dir DIR] [--summary]` | Generate a workflow and check your labeled webhook examples |
| `trace WORKFLOW INPUT` | Capture a typed, digest-only execution receipt |
| `compile WORKFLOW --trace TRACE` | Extract registered operations and apply deduplication and fusion |
| `verify ARTIFACT --trace TRACE` | Replay compiler lineage and validate a supplied trace |
| `digest FILE` | Create a canonical JSON commitment |
| `run ARTIFACT INPUT` | Execute a content-addressed workflow artifact |
| `run-batch ARTIFACT [INPUT] [--input-format raw]` | Stream ordered results from JSON strings or raw lines, including webhook objects |
| `compare-workflows BASELINE CANDIDATE [INPUT]` | Compare exact outcomes for two artifacts over one local log |
| `compare-batch ARTIFACT INPUT --rust-binary PATH` | Compare cold CLI speed and exact JSONL output on your file |
| `verify-batch-receipt RECEIPT ARTIFACT INPUT --rust-binary PATH` | Replay both backends and verify a matching receipt |
| `rollback ARTIFACT INPUT` | Execute the original workflow from the manifest |
| `check-suite ARTIFACT SUITE` | Fail a regression check if any expected output or refusal changes |
| `evaluate ARTIFACT SUITE --trace TRACE` | Run paired evaluation on supplied labels |
| `economics LEDGER` | Include costs of accepted, rejected, and inconclusive attempts |
| `cost-template REPORT --report-sha256 SHA` | Start a cost worksheet bound to each holdout attempt |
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
[Prepare bundled recipes and custom webhooks over MCP](docs/recipes.md#use-recipes-from-an-agent)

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
- [Independent reviewer and holdout custody](docs/holdout-custody.md)
- [Measuring fully loaded costs](docs/cost-measurement.md)
- [Qualification and economics](docs/qualification.md)
- [Verify Anything integration](docs/oracle.md)
- [Upstream research](docs/upstream-research.md)
- [Research on verified workflow optimization](docs/verified-optimization-research.md)
- [Acceptance and release status](docs/acceptance.md)
- [Release verification and publishing](docs/releases.md)
- [Contributing](CONTRIBUTING.md)
- [MIT license](LICENSE)
