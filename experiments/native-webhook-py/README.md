# In-process native webhook probe

Build this experimental wheel from a repository checkout. It compiles the
same Rust parser module as the sibling `native-webhook` worker. The
wheel installs independently of the Distill Anything package.

```sh
python -m pip install maturin==1.16.0
maturin build --release --locked \
  --manifest-path experiments/native-webhook-py/Cargo.toml \
  --interpreter python --out artifacts/native-webhook-wheels
python -m pip install artifacts/native-webhook-wheels/*.whl
```

`distill_webhook_native.extract(data)` takes raw JSON bytes and returns a
normalized branch name for the fixed GitHub pull request path. A `None`
result delegates the original bytes to the Python parser so Python can
resolve ambiguous inputs and supply the canonical refusal reason.

Replay the development comparison with the
[benchmark runner](../webhook_extension_probe.py) after building the
[subprocess worker](../../docs/webhook-native.md). The extension is
experimental and runs in the same process as Python.
