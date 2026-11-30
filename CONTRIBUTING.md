# Contributing

Use Python 3.11 or newer. Run the unit suite and synthetic benchmark listed in
the README. Include the fixture family, input class, invariant, and observed
behavior when reporting a regression. Local synthetic outcomes are suitable
for regression tests. Keep customer data, credentials, and protected holdouts
out of reports and public contributions.

New operations need a typed signature, deterministic semantics, explicit
resource bounds, and a differential test. New passes must preserve errors and
mandatory validations and explain the supported domain. Use the identity and
rollback references in artifacts to record the exact variants evaluated.
