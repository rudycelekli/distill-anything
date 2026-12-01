# Contributing

Use Python 3.11 or newer. Run the unit suite and synthetic benchmark listed in
the README. Include the fixture family, input class, invariant, and observed
behavior when reporting a regression. Local synthetic outcomes are suitable
for regression tests. Keep customer data, credentials, and protected holdouts
out of reports and public contributions.

## Contribute a workflow recipe

Describe the data task, the input contract, and the intended output.
Add an entry to `distillanything/recipes.json` with a synthetic success
example and an expected refusal when the task has unsupported inputs.
Keep the workflow inside the v1 operation set. Reproduce the checks with
`python -m distillanything try YOUR_RECIPE` and include the result in the
pull request. Add performance receipts separately when proposing a speed
claim. [Recipe format and examples](docs/recipes.md)
· [Suggest a recipe](https://github.com/rudycelekli/distill-anything/issues/new?template=workflow-recipe.yml)

New operations need a typed signature, deterministic semantics, explicit
resource bounds, and a differential test. New passes must preserve errors and
mandatory validations and explain the supported domain. Use the identity and
rollback references in artifacts to record the exact variants evaluated.
