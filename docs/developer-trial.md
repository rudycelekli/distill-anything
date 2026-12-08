# Verify your own workflow

Use a real task you already handle, such as normalizing a text log or
extracting a field from a webhook. Work locally with data you can use and
share only the aggregate result. Budget 15 minutes from the start of setup
through the first passing check on your own examples.

## Set up

Start a timer, then create a Python 3.11+ environment in an empty working
folder. The trial installs from a public GitHub archive pinned to a full
commit. Python and pip are sufficient for setup.

```sh
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS or Linux,
or `.\.venv\Scripts\Activate.ps1` in PowerShell. Then install the package.

```sh
python -m pip install "https://github.com/rudycelekli/distill-anything/archive/3c909583098a6504ee6768de12c5d7b346c81692.tar.gz"
```

This archive builds the unreleased `0.5.0a6` source for the trial. A clean
macOS install exercised the text recipe and returned the pinned commit in
`trial-report` without invoking Git.

## Check a webhook workflow

Save one representative payload to a private local file. List the supported
paths to help you fill in `my-spec.json`.

```sh
distill-workflows inspect-webhook sample.json
```

The list contains paths and types. Object keys can contain sensitive
information, so keep this output local too.

Choose the fields you need and substitute their JSON Pointers below. Add
a `--field NAME POINTER` for each output key.

```sh
distill-workflows init-webhook --sample sample.json --field repository /repository/full_name -o my-spec.json
```

1. Open `my-spec.json`. It contains a copy of the sample and its selected
   field types. Fill in the blank `expected` object with the output your
   task requires. Add a separate example with `expected` set to `null`
   for a refusal, such as a required field with the wrong type. Keep the
   spec and generated workflow in a private
   working directory if they contain sensitive data.
   If you have a JSONL log, run `distill-workflows profile-webhook my-spec.json sample.jsonl`
   to find missing fields and incompatible types before labeling examples.
2. Run the scaffold with a new output directory. If a check fails, repeat
   without `--summary` to identify the failing case locally.

   ```sh
   distill-workflows scaffold-webhook my-spec.json --output-dir checked --summary
   distill-workflows trial-report checked
   ```

3. Stop the timer when the trial report returns `match`. The command verifies
   the artifact and replays the saved labels. These checks cover your
   development examples. Use a separately controlled holdout for an
   acceptance decision.

[Field mapping and defaults](workflow-authoring.md#bring-your-own-webhook)
· [Run it on a JSONL log](batch.md#read-webhook-exports-and-text-logs)

## Check a recipe on your own inputs

Start with `normalize-lines` for text or pick another recipe from `catalog`.

```sh
distill-workflows try normalize-lines --output-dir checked
```

Use the structure of `checked/suite.json` to replace the packaged cases
with your own inputs and expected results. `input` is a JSON string
containing the exact text the workflow receives. For example, label a
log record with the expected LF separators and trimmed text. Keep the
suite's `workflow` name and version, and give each new case a unique ID.
If you edit `workflow.json`, compile it to `artifact.json` in a new bundle
directory and copy the label suite there before checking.

```sh
distill-workflows trial-report checked
```

Stop the timer when the report returns `match` for your own cases. Use
`check-suite checked/artifact.json checked/suite.json` to locate a
mismatched case. [Recipe guide](recipes.md)

## Share the result

Post a short report in the [developer trial thread](https://github.com/rudycelekli/distill-anything/issues/1).
Copy the JSON from `trial-report`. It includes the installed version and
the full source commit for the pinned GitHub archive above.
Leave out payloads, full check reports, raw error messages, and artifact files.

```text
Minutes elapsed:
Outcome: own workflow verified / example only / blocked
Trial report JSON, if available:
First friction point, if any:
```

The 15-minute target counts independent developers who verify a workflow
with examples from their own task. Example-only runs and blocked attempts
help identify friction and are recorded separately.
