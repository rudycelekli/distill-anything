"""Opt-in Rust worker for verified line normalization batch artifacts."""
from pathlib import Path
import subprocess

from .batch import _bounded_result, _evaluate, _input_lines
from .codec import MAX_DOCUMENT, Invalid

_FRAME_BYTES = 1_048_576
_FRAME_ROWS = 8192
_VERSION = b"distill-jsonl-v1\n"
_END = bytes(4)
_WAIT_SECONDS = 5


def verify_worker(binary, candidate):
    """Check the verified plan and the explicitly selected local executable."""
    nodes = candidate.nodes
    if len(nodes) != 1 or (nodes[0].op, nodes[0].args, nodes[0].config, nodes[0].id) != (
        "string_steps", ("input",), ("line_endings", "strip"), candidate.output,
    ):
        raise Invalid("Rust accelerator requires one output node with line_endings then strip")
    try:
        path = Path(binary).resolve(strict=True)
        if not path.is_file():
            raise Invalid("Rust worker path must be a regular executable file")
        result = subprocess.run([str(path), "--protocol-version"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=_WAIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Invalid("cannot start the Rust worker at the supplied path") from exc
    if result.returncode or result.stdout != _VERSION:
        raise Invalid("Rust worker protocol version mismatch")
    return str(path)


def _frames(source, immediate):
    inputs, wire = [], bytearray()
    for row in _input_lines(source):
        # Preserve the Python refusal for an oversize original physical line.
        native_row = b"\n" if row is None else row
        if inputs and (len(wire) + len(native_row) > _FRAME_BYTES or len(inputs) >= _FRAME_ROWS):
            yield inputs, wire
            inputs, wire = [], bytearray()
        inputs.append(row)
        wire.extend(native_row)
        if immediate:
            yield inputs, wire
            inputs, wire = [], bytearray()
    if inputs:
        yield inputs, wire


def stream_rust_batch(source, destination, runner, worker, *, flush=False):
    """Stream ordered output and send deferred records through the Python runner."""
    refused, line = 0, 0
    with subprocess.Popen([worker, "--framed"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        try:
            for originals, wire in _frames(source, flush):
                process.stdin.write(len(wire).to_bytes(4, "big"))
                process.stdin.write(wire)
                process.stdin.flush()
                for raw in originals:
                    line += 1
                    result = process.stdout.readline(MAX_DOCUMENT + 1)
                    if result == b"\n":
                        result, outcome = _bounded_result(line, _evaluate(raw, runner))
                        refused += outcome.status != "ok"
                    else:
                        prefix = b'{"fallback":false,"line":%d,"reason":null,"status":"ok","value":"' % line
                        if (raw is None or len(result) > MAX_DOCUMENT
                                or not result.startswith(prefix) or not result.endswith(b'"}\n')):
                            raise Invalid("Rust worker returned an invalid or missing result")
                    destination.write(result)
                    if flush:
                        destination.flush()
            process.stdin.write(_END)
            process.stdin.close()
            if process.wait(timeout=_WAIT_SECONDS) != 0 or process.stdout.read(1):
                raise Invalid("Rust worker did not finish with a clean protocol exit")
        except subprocess.TimeoutExpired as exc:
            raise Invalid("Rust worker did not exit") from exc
        finally:
            if process.poll() is None:
                process.kill()
    return refused
