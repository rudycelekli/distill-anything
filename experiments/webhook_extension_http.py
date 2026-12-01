"""Compare webhook backends through a warm, loopback-only HTTP benchmark."""
import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from pathlib import Path
from socket import IPPROTO_TCP, TCP_NODELAY
from socketserver import TCPServer
from threading import Lock, Thread, local

from distillanything.codec import MAX_INPUT, decode, digest, encode, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _sample_exact
from experiments.webhook_extension_cpu import NATIVE, _mixed
from experiments.webhook_extension_holdout import HOLDOUT_ARCHIVE, ROOT, _file_sha256, _prior_clusters
from experiments.webhook_extension_threads import measure


ROUNDS = 9
CLIENTS = (1, 4)


class LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # The benchmark uses a numeric loopback address. Keep reverse DNS
        # lookups out of startup and avoid depending on a runner's resolver.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def _handler(backend):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True
        timeout = 15

        def log_message(self, *args):
            pass

        def do_POST(self):
            length = self.headers.get("Content-Length", "")
            if (self.path != "/webhook" or not length.isascii() or not length.isdigit()
                    or len(length) > 5 or not 0 < int(length) <= MAX_INPUT):
                self.send_error(400)
                return
            try:
                text = self.rfile.read(int(length)).decode("utf-8")
            except UnicodeError:
                self.send_error(400)
                return
            outcome = backend(text)
            payload = encode(asdict(outcome))
            self.send_response(200 if outcome.status == "ok" else 422)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return Handler


@contextmanager
def _http_client(port):
    clients, guard = [], Lock()
    state = local()

    def post(text):
        connection = getattr(state, "connection", None)
        if connection is None:
            connection = HTTPConnection("127.0.0.1", port, timeout=15)
            with guard:
                clients.append(connection)
            connection.connect()
            connection.sock.setsockopt(IPPROTO_TCP, TCP_NODELAY, 1)
            state.connection = connection
        connection.request("POST", "/webhook", text.encode("utf-8"),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        outcome = Outcome(**decode(response.read()))
        if response.status != (200 if outcome.status == "ok" else 422):
            raise ValueError("HTTP status does not match the result status")
        return outcome

    try:
        yield post
    finally:
        for connection in clients:
            connection.close()


@contextmanager
def _endpoint(backend):
    with LoopbackHTTPServer(("127.0.0.1", 0), _handler(backend)) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            with _http_client(server.server_port) as post:
                yield post
        finally:
            server.shutdown()
            thread.join()


def measure_http(texts, labels, backends, *, clients=CLIENTS, rounds=ROUNDS):
    """Run the same backend comparison through persistent HTTP connections."""
    with ExitStack() as stack:
        controls = {name: stack.enter_context(_endpoint(backend)) for name, backend in backends.items()}
        return measure(texts, labels, controls, thread_counts=clients, rounds=rounds)


def run(directory):
    from distill_webhook_native import extract

    reference = load(ROOT / "results/webhook/extension-holdout.json")
    selection = _sample_exact(reference["holdout"]["selected"], directory / HOLDOUT_ARCHIVE,
                              reference["beacon"]["randomness"], exclude=_prior_clusters(directory))
    artifact = compile_workflow(parse(WORKFLOW))
    if _metadata(selection) != reference["holdout"] or artifact["sha256"] != reference["artifact_sha256"]:
        raise ValueError("replay differs from the published sample or artifact")
    fallback = prepare_artifact(artifact)

    def extension(text):
        value = extract(text.encode("utf-8"))
        return fallback(text) if value is None else Outcome("ok", value)

    controls = {**BASELINES, NATIVE: extension}
    texts = [case.raw for case in selection.cases]
    labels = [Outcome("ok", case.expected) for case in selection.cases]
    mixed, mixed_labels = _mixed(texts, labels)
    binary_sha = _file_sha256(import_module(extract.__module__).__file__)
    return {
        "version": 1, "scope": "warm persistent HTTP/1.1 on loopback, exact paired replay",
        "host": _host(), "rounds": ROUNDS, "cases_per_round": len(texts),
        "holdout": reference["holdout"], "reference_report_sha256": digest(reference),
        "artifact_sha256": artifact["sha256"], "extension_sha256": binary_sha,
        "matches_holdout_extension_binary": binary_sha == reference["extension_sha256"],
        "runner_sha256": _file_sha256(__file__),
        "scenarios": {"authentic": measure_http(texts, labels, controls),
                      "mixed": measure_http(mixed, mixed_labels, controls)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory))
