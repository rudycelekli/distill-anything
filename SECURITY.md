# Security

Run the core locally against data you are authorized to process. Treat every
input and returned string as data. The IR permits an enumerated set of pure
operations. The CLI opens user-selected input and output paths, and the
optional MCP surface uses in-memory JSON only. Use operating-system
isolation for untrusted surrounding processes and resource consumption.

Trace and artifact hashes give reproducible identity and integrity checks.
The caller establishes provenance and authority. Even digest-only traces
can identify low-entropy values and belong in private evidence stores.

Review public holdout aggregates before sharing them. The exporter omits
cohorts with fewer than ten distinct clusters and keeps the overall
disposition private. Use one approved projection per frozen report.

Report suspected security issues privately to the project maintainer before
sharing sensitive details or customer artifacts publicly.

Output publication uses a private staging file in the destination directory.
An interrupted process can leave an unlinked staging name there. Use an
authorized private destination for sensitive results and clean up abandoned
`.distill-*` files after confirming their writer has stopped.

The custody CLI's optional direct reference executes a reviewer-approved
Python file in the evaluator process. The reviewer selects it explicitly
and freezes the raw-byte SHA-256 before evaluation. Treat it as trusted
code, vet its dependencies, and keep the review environment restricted.
Candidate workflow artifacts grant no access to that reference loader.
