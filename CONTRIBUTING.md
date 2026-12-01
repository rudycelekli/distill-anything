# Contributing

Use Python 3.11 or newer. Run the unit suite and synthetic benchmark listed in
the README. Include the fixture family, input class, invariant, and observed
behavior when reporting a regression. Local synthetic outcomes are suitable
for regression tests. Keep customer data, credentials, and protected holdouts
out of reports and public contributions.

## Contribute a workflow recipe

Describe the data task, the input contract, and the intended output.
Copy one entry from [the catalog](distillanything/recipes.json) to
`my-recipe.json`. Give it a new name and a synthetic success example.
Include an expected refusal if the task has unsupported inputs. Keep the
workflow inside the v1 operation set.

```sh
distill-workflows check-recipe my-recipe.json --format text
```

Add `--output-dir checked` to save the artifact and its exact labels.
Replay them with `distill-workflows trial-report checked`.

After the checks pass, add the entry to `distillanything/recipes.json`.
Run `python -m distillanything try YOUR_RECIPE` from your checkout to
verify catalog integration, then include the result in the pull request.
Add performance receipts when proposing a speed claim.
[Recipe format and examples](docs/recipes.md)
· [Suggest a recipe](https://github.com/rudycelekli/distill-anything/issues/new?template=workflow-recipe.yml)

New operations need a typed signature, deterministic semantics, explicit
resource bounds, and a differential test. New passes must preserve errors and
mandatory validations and explain the supported domain. Use the identity and
rollback references in artifacts to record the exact variants evaluated.
