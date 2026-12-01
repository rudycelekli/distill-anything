"""Compare warm loopback HTTP latency and isolated server resource use."""
import argparse
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from http.server import ThreadingHTTPServer
from importlib import import_module
from multiprocessing import get_context
from pathlib import Path
from threading import Thread
from time import perf_counter_ns, process_time_ns
import sys

from distillanything.codec import digest, load, write_new
from distillanything.compiler import compile_workflow, prepare_artifact
from distillanything.ir import parse
from distillanything.runtime import Outcome
from experiments.webhook_baselines import BASELINES
from experiments.webhook_benchmark import WORKFLOW, _host, _metadata, _sample_exact
from experiments.webhook_extension_cpu import NATIVE, _mixed
from experiments.webhook_extension_holdout import HOLDOUT_ARCHIVE, ROOT, _file_sha256, _prior_clusters
from experiments.webhook_extension_http import CLIENTS, ROUNDS, _handler, _http_client
from experiments.webhook_extension_threads import measure


def _server(control, arm, artifact):
    from resource import RUSAGE_SELF, getrusage

    if arm == NATIVE:
        from distill_webhook_native import extract

        fallback = prepare_artifact(artifact)
        binary_path = import_module(extract.__module__).__file__

        def backend(text):
            value = extract(text.encode("utf-8"))
            return fallback(text) if value is None else Outcome("ok", value)
    else:
        binary_path = None
        backend = BASELINES[arm]

    def usage():
        peak = getrusage(RUSAGE_SELF).ru_maxrss
        return {"cpu_ns": process_time_ns(), "peak_rss_bytes": peak if sys.platform == "darwin" else peak * 1024}

    with control, ThreadingHTTPServer(("127.0.0.1", 0), _handler(backend)) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            control.send((server.server_port, binary_path, usage()))
            while control.recv() == "snapshot":
                control.send(usage())
        except EOFError:
            pass
        finally:
            server.shutdown()
            thread.join()


def _receive(control, arm):
    if not control.poll(20):
        raise ValueError(f"server did not respond to control channel for {arm}")
    return control.recv()


@contextmanager
def _isolated_endpoint(arm, artifact, extension_sha):
    context = get_context("spawn")
    control, worker = context.Pipe()
    process = context.Process(target=_server, args=(worker, arm, artifact))
    with control, worker:
        start = perf_counter_ns()
        process.start()
        worker.close()
        try:
            port, binary_path, startup = _receive(control, arm)
            startup["wall_ns"] = perf_counter_ns() - start
            if arm == NATIVE and _file_sha256(binary_path) != extension_sha:
                raise ValueError("isolated process loaded a different extension binary")

            def snapshot():
                control.send("snapshot")
                return _receive(control, arm)

            with _http_client(port) as post:
                yield post, snapshot, startup
            control.send("stop")
            process.join(timeout=10)
            if process.exitcode != 0:
                raise ValueError(f"server did not shut down cleanly for {arm}")
        finally:
            if process.is_alive():
                process.kill()
                process.join(timeout=5)
            process.close()


def measure_service(texts, labels, artifact, extension_sha, *, clients=CLIENTS, rounds=ROUNDS):
    accepted = sum(label.status == "ok" for label in labels)
    if not accepted:
        raise ValueError("expected at least one successful label")
    names = (*BASELINES, NATIVE)
    results = {}
    for count in clients:
        with ExitStack() as stack:
            controls, sensors, startups = {}, {}, {}
            for name in names:
                controls[name], sensors[name], startups[name] = stack.enter_context(
                    _isolated_endpoint(name, artifact, extension_sha))
            initial = {}

            def snapshot_after_warmup():
                initial.update({name: sample() for name, sample in sensors.items()})

            result = measure(texts, labels, controls, thread_counts=(count,), rounds=rounds,
                             after_warmup=snapshot_after_warmup)[str(count)]
            for name, sample in sensors.items():
                final = sample()
                cpu_ns = final["cpu_ns"] - initial[name]["cpu_ns"]
                result["arms"][name]["server_resources"] = {
                    "startup": startups[name], "after_warmup": initial[name], "final": final,
                    "warm_cpu_ns": cpu_ns,
                    "warm_cpu_ns_per_accepted": str(Fraction(cpu_ns, rounds * accepted)),
                }
            result["accepted_outputs_per_arm"] = accepted * rounds
            result["lowest_cpu_direct"] = min(
                BASELINES, key=lambda name: result["arms"][name]["server_resources"]["warm_cpu_ns"])
            result["lowest_p95_direct"] = min(
                BASELINES, key=lambda name: result["arms"][name]["p95_per_case_median_wall_ns"])
            results[str(count)] = result
    return results


def run(directory):
    if sys.platform not in ("linux", "darwin"):
        raise ValueError("server resource measurements support Linux and macOS")
    from distill_webhook_native import extract

    reference = load(ROOT / "results/webhook/extension-holdout.json")
    selection = _sample_exact(reference["holdout"]["selected"], directory / HOLDOUT_ARCHIVE,
                              reference["beacon"]["randomness"], exclude=_prior_clusters(directory))
    artifact = compile_workflow(parse(WORKFLOW))
    if _metadata(selection) != reference["holdout"] or artifact["sha256"] != reference["artifact_sha256"]:
        raise ValueError("replay differs from the published sample or artifact")
    binary_sha = _file_sha256(import_module(extract.__module__).__file__)
    texts = [case.raw for case in selection.cases]
    labels = [Outcome("ok", case.expected) for case in selection.cases]
    mixed_texts, mixed_labels = _mixed(texts, labels)
    return {
        "version": 1, "scope": "warm loopback HTTP, separate server processes, exact paired replay",
        "host": _host(), "rounds": ROUNDS, "cases_per_round": len(texts),
        "holdout": reference["holdout"], "reference_report_sha256": digest(reference),
        "artifact_sha256": artifact["sha256"], "extension_sha256": binary_sha,
        "matches_holdout_extension_binary": binary_sha == reference["extension_sha256"],
        "source_sha256": {filename: _file_sha256(Path(__file__).with_name(filename)) for filename in (
            "webhook_extension_service.py", "webhook_extension_http.py", "webhook_extension_threads.py",
            "webhook_baselines.py")},
        "scenarios": {"authentic": measure_service(texts, labels, artifact, binary_sha),
                      "mixed": measure_service(mixed_texts, mixed_labels, artifact, binary_sha)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive_directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_new(args.output, run(args.archive_directory))
