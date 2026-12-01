# Verify your own webhook workflow

Use a real webhook task you already handle, such as extracting a repository
name or normalizing a ticket label. Work locally with payloads you can use,
and share only the aggregate result. Budget 15 minutes from the start of
setup through the first passing check on your own examples.

## Set up

Start a timer, then clone the repository and create a Python 3.11+
environment. The trial uses the GitHub checkout for the scaffold and
summary commands.

```sh
git clone https://github.com/rudycelekli/distill-anything.git
cd distill-anything
git rev-parse HEAD
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS or Linux,
or `.\.venv\Scripts\Activate.ps1` in PowerShell. Then install and check the
packaged examples.

```sh
python -m pip install .
distill-workflows try webhook-priority --format text
```

## Check your workflow

1. Copy [the webhook spec](../examples/workflows/webhook-scaffold.json) to
   a file called `my-spec.json`. Change the field mappings and example
   inputs. Label at least one successful input and one refusal. Set the
   expected value to `null` for a refusal, such as a required field with
   the wrong type. Keep the spec and generated workflow in a private
   working directory if they contain sensitive data.
2. Run the scaffold with a new output directory. If a check fails, repeat
   without `--summary` to identify the failing case locally.

   ```sh
   distill-workflows scaffold-webhook my-spec.json --output-dir checked --summary
   distill-workflows verify checked/artifact.json
   ```

3. Stop the timer when the summary reports `match` and artifact verification
   returns `ok`. The checks cover your development examples. Use a separately
   controlled holdout for an acceptance decision.

[Field mapping and defaults](workflow-authoring.md#bring-your-own-webhook)
· [Run it on a JSONL log](batch.md#read-webhook-exports-and-text-logs)

## Share the result

Post a short report in the [developer trial thread](https://github.com/rudycelekli/distill-anything/issues/1).
Use the commit from setup and copy only the JSON summary. Leave out
payloads, full check reports, raw error messages, and artifact files.

```text
Platform and Python:
Checkout commit:
Minutes elapsed:
Outcome: own workflow verified / example only / blocked
Aggregate summary, if available:
First friction point, if any:
```

The 15-minute target counts independent developers who verify a workflow
with examples from their own task. Example-only runs and blocked attempts
help identify friction and are recorded separately.
