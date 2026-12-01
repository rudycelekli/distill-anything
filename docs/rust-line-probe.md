# Rust JSONL normalization probe

A standalone Rust process handled 1.07 million records per second on
32,768 valid JSONL inputs. The fastest Python control used `orjson` and
handled 234,123 records per second. Rust was 4.57× faster on this workload.
Every emitted record matched its expected line number, status, value,
reason, and fallback flag.

| Implementation | Median records/s |
| --- | ---: |
| Rust with `serde_json` | 1,070,243 |
| Direct Python with `orjson` | 234,123 |
| Direct Python with the standard library | 153,848 |
| Distill's JSONL driver with a direct Python transform | 63,465 |

Each elapsed sample starts a fresh process, sends the same input through
stdin, and collects stdout. The harness warms each arm once, rotates arm
order across nine measured rounds, and checks decoded results after timing.
The fixtures cover CRLF, CR, LF, and Unicode trimming. The run used macOS
arm64, CPython 3.14.4, `orjson` 3.13.0, and Rust 1.99.1.
[Raw timings, environment, and fixture hash](../results/runtime/rust-line-probe-macos-arm64.json)

The probe covers valid strings in one normalization workflow. The production
driver also enforces wire and output limits, refuses malformed records, and
continues after a refusal. A production accelerator would need parity on
those cases plus packaging and performance evidence across the supported
platforms. The PyPI package currently uses the Python runtime.

## Reproduce

Run from the checkout. The optional JSON dependency belongs in a benchmark
environment.

```sh
python -m pip install orjson==3.13.0
cargo build --locked --release --manifest-path experiments/rust-line-normalization/Cargo.toml
python -m examples.rust_line_probe --with-orjson \
  --rust-binary experiments/rust-line-normalization/target/release/distill-line-normalization-probe \
  --output rust-line-probe.json
```
