# Research direction for verified workflow optimization

Start with deterministic text and JSON batch workflows. The product goal
is to guarantee an explicit equivalence contract where a proof exists,
report what was tested elsewhere, and decline promotion when a stronger
baseline wins. Performance claims
apply to the exact workload, hardware, versions, and operating conditions
measured. [Architecture](architecture.md) · [Qualification policy](qualification.md)

The Rust preview establishes a useful starting point. On hosted Linux,
macOS, and Windows, it ran file-backed batches 2.98–5.29× as fast as the
default Python engine across valid and mixed input. It beat both direct
Python controls on Linux and Windows for valid input. The direct
`orjson` control was faster on macOS. All six hosted platform/Python
combinations passed parity tests. These are measurements of one eligible
line-normalization workflow. The benchmark includes startup and file
publication. [Hosted measurements and raw samples](rust-accelerator-results.md)

## Research to adopt

| Technique | Application to Distill | Evidence boundary |
| --- | --- | --- |
| Translation validation | Verify each proposed rewrite against the source plan with an independent checker. Bind its claim to the original, transformed artifact, semantics version, and checked assumptions. | Alive2 validates bounded compiler transformations. A Distill checker needs its own IR semantics, including refusal and fallback behavior. [Alive2, PLDI 2021](https://pldi21.sigplan.org/details/pldi-2021-papers/5/Alive2-Bounded-Translation-Validation-for-LLVM) |
| Optimization-directed fuzzing | Generate inputs that reach individual compiler rules and native fast paths, then compare all observable outputs. Keep counterexamples as regressions. Seed the evaluator with a deliberately wrong implementation. | Passing generated cases demonstrates coverage of those cases. [Optimuzz, PLDI 2025](https://pldi25.sigplan.org/details/pldi-2025-papers/26/Optimization-Directed-Compiler-Fuzzing-for-Continuous-Translation-Validation) |
| Equality saturation | Explore equivalent pure subplans once the rewrite rules and preconditions have stable semantics. Include earlier refusal behavior and observable checks in equivalence. | Search returns candidates under a cost model. Semantic validation and performance measurement are separate. [egg, POPL 2021](https://arxiv.org/abs/2004.03082) |
| Workload-aware strategy search | Race verified implementations across record size, invalid-input rate, CPU, and batch size. Start with a small finite strategy grid and measure startup, p95, memory, and throughput. | Ansor demonstrates the approach in tensor compilation. Distill must validate its own cost estimates on held-out workflows. [Ansor, OSDI 2020](https://www.usenix.org/conference/osdi20/presentation/zheng) |

For the JSON path, EverParse illustrates the value of specifying parser
semantics independently of a fast implementation. Its proof is for its
own binary message formats. Distill's specification needs to cover
duplicate members, escaped key equality, finite numbers, depth limits,
and the exact refusal outcome. Parser throughput work such as simdjson
motivates testing faster implementations after their behavior matches
that contract. [EverParse](https://www.usenix.org/conference/usenixsecurity19/presentation/delignat-lavaud)
· [simdjson paper](https://arxiv.org/abs/1902.08318)

The strict Python codec now keeps a decoder per thread and checks the
depth boundary on nonempty containers. The first node below the depth
limit is always a child of a nonempty container at the limit, so the
depth walk can omit scalar stack entries while still rejecting every
out-of-bound scalar or container. The JSON parser still validates all
members and numbers. The expanded regression suite tests that boundary
and preserves byte input encoding behavior. [Codec tests](../tests/test_distill.py)

## First equivalence check

```sh
python -m examples.check_line_endings
```

One model defers emitting LF until it knows whether a CR is followed by LF.
The other emits it immediately and absorbs the following LF. The checker
explores reachable pairs of states, tests each possible next symbol
class, and compares final output at every reachable state. It finds two
reachable pairs and six transitions. The alphabet partitions into CR, LF,
and copied-through characters. A mutation that forgets to absorb the
second character is rejected with CRLF as the counterexample.

Trimming can commute with this newline transformation because the rewrite
changes only CR and LF, both of which count as whitespace, and leaves the
order and identity of non-whitespace characters intact. The checker
establishes equivalence of the newline models over decoded text. The Rust
implementation, whitespace classification, JSON decoding, encoding,
wire limits, and error handling have separate implementation evidence
from the parity matrix.

## Experiment that can establish a market advantage

1. **Measure a second real workload.** Start with nested JSON extraction
   and normalization, using a consenting operator's representative
   workload. Freeze the reference semantics, eligible direct baselines,
   input-size cohorts, and promotion policy before opening the protected
   split. Build development and regression cases separately.
2. **Isolate the cost of the work.** Profile parsing, transformation,
   encoding, process overhead, verification, and I/O. Compare Distill
   with an optimized direct implementation and with an existing tool
   where its full behavior can match the same contract. For JSON filters,
   test jq. For structured batch transforms, test the relevant Polars
   path. Disclose any adapter overhead and functionality differences.
   [jq manual](https://jqlang.org/manual/) · [Polars optimizer](https://docs.pola.rs/user-guide/lazy/optimizations/)
3. **Promote only on evidence.** Require zero critical failures and the
   published workload quality, speed, and cost gates. Measure paired p95,
   throughput, peak memory, and fully loaded cost per accepted result.
   Report regressions and losses alongside wins. The reviewer owns
   the protected split and approves the scoped conclusion.
   [Acceptance thresholds](qualification.md) · [Cost measurement](cost-measurement.md)

The initial product advantage to test is whether developers can turn a
repeatable workflow into a verified, benchmarked artifact faster than they
can build and maintain the same evidence themselves. Measure time to first
valid result, time to a usable comparison, and repeat use with the first
five developers. An elapsed runtime win and a developer adoption win are
separate outcomes. [Developer trial](https://github.com/rudycelekli/distill-anything/issues/1)
