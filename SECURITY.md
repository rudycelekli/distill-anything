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

## Dependency advisories

The read-only **Dependency audit** GitHub workflow checks the core and MCP
Python resolutions and all four Cargo lockfiles against OSV. Its receipt
records the package versions, Cargo lock checksums, and advisory IDs. The
Python results apply to the checked interpreter and dependency resolution.
OSV coverage changes as advisories are published.
[OSV query documentation](https://google.github.io/osv.dev/post-v1-querybatch/)
· [Recorded dependency inventory and results](results/security/dependency-audit.json)

To repeat the audit from a checkout, use a separate Python 3.14 environment.

```sh
python -m pip install --dry-run --ignore-installed --index-url https://pypi.org/simple --report core.json .
python -m pip install --dry-run --ignore-installed --index-url https://pypi.org/simple --report mcp.json '.[mcp]'
python scripts/audit_dependencies.py core.json mcp.json
```

The script exits with an error for advisory matches or incomplete provider
responses. Requests contain only public package names, versions, and
ecosystems.
