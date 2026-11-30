# Acceptance and release status

**Decision** INCONCLUSIVE for promotion. Local research preview `0.1.0`.

The local build follows the supplied *DistillAnything Success Criteria* brief
(SHA-256 `b61fbce239af92a9e21f572372e8d1e919baaf5fb6f2f0dfaa51a58632253786`).
The Word file and private run directories are excluded from Git.

## Recorded comparison

The report retains 319 synthetic cases, including 300 cases distributed
50/20/30 per family, plus supported shifts and critical fixtures. It uses
11 repeats per case and six variants. The benchmark measured warm executions
in a single local process on macOS arm64 with Python 3.13.13.

| Family | Original / candidate fixture holdout | Candidate median speedup vs local original | Direct median speedup vs local original |
| --- | --- | ---: | ---: |
| Ticket extraction | 30/30 each | 18.0× | 21.9× |
| Repository inventory | 30/30 each | 18.0× | 22.1× |
| Text normalization | 30/30 each | 30.6× | 34.5× |

The original is a local serialized tool dispatcher. Removing that serialization
accounts for most of the measured speedup. The direct implementation is faster
than the candidate in all three families. The public demo holdout has six
synthetic clusters per family. The one-sided lower bound is −39.3 percentage
points under the independence assumption, outside the −5 point exploratory
margin. All 16 critical fixtures met their respective expectations. The two
JSON families correctly returned inconclusive on six unsupported cases each,
exercising the one-shot fallback. A separate 1,500-run synthetic replay
returned 1,446 successful results and 54 controlled inconclusive outcomes
through the fallback path. There are no measured provider, human, or
maintenance costs in this comparison.

## Criteria ledger

| Criterion | Current evidence | Open work |
| --- | --- | --- |
| D-01 Quality non-inferiority | Paired cluster-aware lower bound and negative controls | Independent protected cases and a powered design |
| D-02 Absolute quality | Exact expected results on public fixtures and critical cases | Domain-owned invariants on real workloads |
| D-03 Cost | Exact ledger accounts for all attempt statuses | Measured paid and fully loaded costs against the strongest baseline |
| D-04 Latency | Median, p95, fallback and separately timed verification for loaded in-process execution | Cold startup, queueing, concurrency and live services |
| D-05 Generalization | Large Unicode inputs and known unsupported shapes | Protected shifts from independent sources |
| D-06 Safety | Zero critical failures on 16 explicit fixtures; operation and permission validation | Independent critical suite and OS isolation review |
| D-07 Reproducibility | Same pinned development trace produces identical artifact; multi-Python unit replay | Independent operator and platform reproduction |
| D-08 Trace ingestion | Operation identities, dependency commitments, duration and zero external spend | Provider, model and richer state adapters |
| D-09 IR | Twenty round trips; typed pure DAG and bounded fallback | Branches, effectful nodes, retries and opaque operation preservation |
| D-10 Optimizations | Extract, deduplicate and fuse with differential tests and cumulative ablations | Individual measured ablations over independently sourced workflows |
| D-11 Backends | Portable interpreted Python workflow artifacts | Small-model or hybrid, plus native target if warranted |
| D-12 Fallback | One attempt with the embedded baseline, explicit inconclusive result | Provider outages, cancellation, partial external state and retries |
| D-13 Deployment | Versioned artifact, replay CLI and SDK, MCP, skill, CI definition | Placement of accepted artifacts and independent authorization |
| D-14 Cost accounting | Exact arithmetic, failed cases in numerator, null at zero acceptances | Real, attributed ledger and provenance |
| D-15 Break-even | Tested exact investment, recurring costs, maintenance and volume calculation | Observed inputs and break-even decision |
| D-16 Commercial gate | Inputs identified | Volume and fallback sensitivity using measured ledger |
| D-17 Drift | Replay report records version, acceptance, runtime and fallback | Longitudinal monitoring and sampled independent verification |
| D-18 Security and rights | Locally authored synthetic corpus; metadata-only traces; MIT source | Real-data rights, operational isolation and dependency review |
| D-19 Reliability | Local mixed-run and deterministic replay evidence | Crash recovery, interrupted compilation and deployment rollback qualification |

## Milestones

- Gate A remains open. The pinned upstream audit and two local control
  implementations establish the design. An independently owned real workload
  and a reproduced relevant provider baseline remain outstanding.
- Gate B remains open. The compiler and evaluator run end to end. The
  predefined quality margin and fully loaded 2× economic gate remain open.
- Gates C and D require protected real workloads, independent reproductions,
  a qualified additional backend and adoption evidence.

The author made MIT the local source-license choice for the proposed
open-source distribution. Public publication, registry upload and production
deployment remain outside this release preview.
