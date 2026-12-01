# Distill Anything status and next milestones

Evidence snapshot for December 1, 2026. Distill Anything is a public research
alpha for bounded, deterministic text and JSON workflows. Production
qualification remains inconclusive.

## What users can run today

| Channel | State | Evidence |
| --- | --- | --- |
| Public install | `distill-anything-workflows==0.5.0a5` is the published alpha. The core demo runs offline on Python 3.11+. | [PyPI files](https://pypi.org/project/distill-anything-workflows/0.5.0a5/#files), [GitHub prerelease](https://github.com/rudycelekli/distill-anything/releases/tag/v0.5.0a5), [publisher and file verification](../results/releases/0.5.0a5-provenance.json) |
| Source checkout | `main` has webhook drafting from a sample, selector coverage and alias diagnostics, recipe label suites, exact regression checks, and comparison reports for workflow changes. Optional stdio MCP can prepare artifacts and replay label suites. | [Trial guide](developer-trial.md), [MCP and recipes](recipes.md), [batch comparison](batch.md#compare-two-workflow-versions) |
| Accelerators | The opt-in Rust worker supports line-ending normalization followed by `strip`. The in-process nested webhook extension remains a research build. | [Rust worker preview](rust-accelerator.md), [webhook research](webhook-native.md) |
| Next alpha | `0.5.0a6` is an unpublished candidate. Both distributions rebuilt byte for byte. All nine installed core and MCP checks passed on Linux, macOS, and Windows with Python 3.11, 3.14, and 3.15. | [Candidate source at `ed64097`](https://github.com/rudycelekli/distill-anything/commit/ed64097dac0a5390563ed2058667c65b831f8fee), [exact-wheel verification](https://github.com/rudycelekli/distill-anything/actions/runs/46751507837), [release procedure](releases.md) |

The exact candidate file digests are:

- Wheel `820270688cd9477d4ceaf42ae43cfddec032c381d4d2ad97a43913d6884fa9a5`
- Source archive `0e5ccbd2feeea3d2316e02e40872813d988393ee03beb6663f406429f11ca99b`

The most recent engine change in this snapshot passed 165 local tests and
18 hosted jobs. The dependency audit for candidate source `7933f88` checked
50 resolved or locked packages and returned zero known advisories at the
time of the check. [Engine CI](https://github.com/rudycelekli/distill-anything/actions?query=sha%3A37a1da9ec216866f4f1e69a4d5c64ac71fdbc677)
· [Scoped dependency audit](https://github.com/rudycelekli/distill-anything/actions/runs/46745364510)

## What the measurements support

| Workload | Measured result | Recommendation |
| --- | --- | --- |
| Mixed JSONL line normalization | All four implementations emitted identical bytes on 32,768 rows, including 698 refusals, across 21 rounds per runner. Rust and direct `orjson` p95 were 118.440 and 121.463 ms on Linux, 221.560 and 224.491 ms on Windows, and 152.439 and 139.879 ms on macOS. | Rust accelerates the equivalent Python engine path on these runners. Compare with direct code on the deployment host for a fixed pipeline. [Raw results and protocol](rust-accelerator-results.md#direct-controls-on-mixed-inputs) |
| Nested pull-request events, warm | On 256 repository-disjoint public cases, the in-process Rust prototype matched all outputs. Warm p95 was 55.084 µs versus 170.875 µs for the strongest measured direct Python control on one macOS arm64 host. | Consider the prototype for persistent processes. Fresh-process results favored direct Python at 1 and 32 records and the extension at 128 and 256. [Public holdout and cold replay](webhook-native.md#fresh-public-extension-holdout) |
| Nested pull-request events, CPU use | The warm CPU replay measured 36.69 µs versus 118.45 µs per accepted authentic event for the Rust extension and lowest-CPU direct control, respectively. | Use this as a measured compute input for a cost study. The comparison still needs billing, verification, human oversight, and allocated operating costs. [CPU measurements](webhook-native.md#cpu-usage-per-accepted-output) |

Public archive and generated results establish the documented output parity
and timing on the tested workloads. Customer-scale behavior, organizationally
independent acceptance, and fully loaded economics remain open.

## What comes next

| Priority | Next action and owner | Evidence required to close it |
| --- | --- | --- |
| 1. Developer trials | The maintainer recruits developers who already handle text, JSONL, or webhook data. Each participant uses the public [trial guide](developer-trial.md) on a task of their own. The tracker has **0 of 5 qualifying reports**. | Five distinct external participants record setup-to-match time of 15 minutes or less, the aggregate result, and any friction. Example runs and local rehearsals are recorded separately. [Trial tracker](https://github.com/rudycelekli/distill-anything/issues/1) |
| 2. Protected acceptance | A custodian separate from candidate tuning freezes a real workload, its labels, the candidate, and the strongest eligible direct baseline. An internal team member can perform this role with separate custody and decision authority. | A separately pinned report covers exact typed outputs, expected refusals, shifts, and critical cases. An independent reviewer records the decision. [Custody procedure](holdout-custody.md) |
| 3. Fully loaded economics | The custodian and finance or operations owner collect attributable compute, verification, retry, labor, training, development, and maintenance records for both arms, using observed workload volume and rate evidence. | Both arms have complete attributable costs per accepted outcome and p95 on the same held-out workload. The locked policy and reviewer decision determine whether to recommend promotion. [Cost measurement](cost-measurement.md), [qualification policy](qualification.md) |
| 4. Publish and verify the next alpha | The release owner authorizes the exact candidate and its files. The maintainer publishes the same wheel and source archive to GitHub and PyPI. | Public digest and publisher attestation checks pass for both files. A clean registry install runs the demo and the current trial workflow. [Release procedure](releases.md) |

See the [full acceptance ledger](acceptance.md) for the original success
criteria, evidence, and open production gates.
