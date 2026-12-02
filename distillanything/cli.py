"""Command-line driver for capture, compilation, execution and replay."""
import argparse
import json
import sys
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from .codec import MAX_INPUT, MAX_REPORT, Invalid, digest, encode, fields, load, new_output, write_new, write_new_bytes
from .compiler import PASSES, compile_plan, compile_workflow, inspect_workflow, prepare_artifact, prepare_plan
from .drift import compare_windows
from .economics import sensitivity, summarize
from .evaluate import evaluate
from .ir import WorkflowValidationError, parse
from .measurement import build_ledger, cost_template
from .qualification import qualify
from .runtime import capture, execute, run_workflow


def _parser():
    parser = argparse.ArgumentParser(prog="distill", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, args, help_text in (
        ("demo", (), "run the installed offline demonstration"),
        ("catalog", (), "list packaged workflow examples"),
        ("try", ("recipe",), "compile and check an offline workflow example"),
        ("check-recipe", ("document",), "check a standalone workflow recipe before contributing it"),
        ("init-webhook", (), "export an editable webhook specification"),
        ("inspect-webhook", ("input",), "list usable selectors in a sample JSON object"),
        ("profile-webhook", ("spec",), "count selector outcomes over unlabeled JSON Lines"),
        ("trial-report", (), "verify a local workflow bundle and emit shareable trial totals"),
        ("scaffold-webhook", ("spec",), "build and check a workflow from labeled webhook examples"),
        ("schema", (), "print the v1 workflow JSON Schema"),
        ("inspect", ("workflow",), "check workflow types and preview compiler passes"),
        ("trace", ("workflow", "input"), "capture a digest-only execution trace"),
        ("compile", ("workflow",), "compile a versioned workflow artifact"),
        ("verify", ("artifact",), "verify artifact transformation lineage"),
        ("digest", ("document",), "hash canonical JSON for an independently shared pin"),
        ("run", ("artifact", "input"), "execute a compiled workflow"),
        ("run-batch", ("artifact",), "execute a compiled workflow over JSON Lines"),
        ("compare-workflows", ("baseline", "candidate"), "compare two workflow artifacts on the same JSON Lines"),
        ("compare-batch", ("artifact",), "compare Python and Rust batch speed and exact outputs"),
        ("verify-batch-receipt", ("receipt", "artifact"), "replay and verify a matching batch receipt"),
        ("rollback", ("artifact", "input"), "execute the artifact's baseline"),
        ("check-suite", ("artifact", "suite"), "check exact expected results and refusals"),
        ("evaluate", ("artifact", "suite"), "compare paired outcomes against supplied labels"),
        ("economics", ("ledger",), "summarize cost per independently accepted outcome"),
        ("cost-template", ("report",), "create cost observations bound to a paired report"),
        ("measure-costs", ("report", "observations"), "attribute pinned cost evidence to paired attempts"),
        ("sensitivity", ("scenario",), "stress monthly savings and payback"),
        ("qualify", ("report", "policy"), "apply a pinned qualification policy to paired evidence"),
        ("drift", ("previous", "current", "previous_policy", "current_policy"),
         "compare independent evaluation windows and flag drift"),
    ):
        command = commands.add_parser(name, help=help_text)
        for arg in args:
            command.add_argument(arg, help="recipe name from catalog" if arg == "recipe" else "path to a JSON document")
        command.add_argument("-o", "--output", help="publish to a new JSONL file" if name == "run-batch"
                             else "publish to a new JSON file")
        if name == "schema":
            command.add_argument("--webhook", action="store_true", help="export the webhook scaffold JSON Schema")
        if name in ("compile", "evaluate", "verify", "inspect", "check-suite"):
            command.add_argument("--trace", help="path to matching trace JSON")
        if name in ("run", "rollback", "verify", "run-batch", "check-suite"):
            command.add_argument("--artifact-sha256", help="trusted expected artifact commitment")
        if name == "check-suite":
            command.add_argument("--suite-sha256", help="trusted expected label suite commitment")
            command.add_argument("--summary", action="store_true", help="report counts without case IDs or hashes")
        if name == "run-batch":
            command.add_argument("input", nargs="?", default="-", help="UTF-8 line stream from a file or stdin")
            command.add_argument("--input-format", choices=("json-string", "raw"), default="json-string",
                                 help="decode a JSON string or pass each UTF-8 line as text")
            command.add_argument("--trace", help="verify the original trace commitment before reading inputs")
            command.add_argument("--rust-binary", help="opt in to a trusted local Rust worker executable")
        if name == "compare-workflows":
            command.add_argument("input", nargs="?", default="-", help="UTF-8 line stream from a file or stdin")
            command.add_argument("--input-format", choices=("json-string", "raw"), default="json-string",
                                 help="decode a JSON string or pass each UTF-8 line as text")
            command.add_argument("--input-sha256", help="trusted SHA-256 of the raw input stream")
            for arm in ("baseline", "candidate"):
                command.add_argument(f"--{arm}-sha256", help=f"trusted {arm} artifact commitment")
                command.add_argument(f"--{arm}-trace", help=f"path to the matching {arm} trace")
        if name == "profile-webhook":
            command.add_argument("input", nargs="?", default="-", help="raw UTF-8 JSON Lines from a file or stdin")
            command.add_argument("--alias-conflicts", action="store_true",
                                 help="count shadowed paths with different outputs or invalid values")
        if name == "init-webhook":
            command.add_argument("--sample", help="local JSON object to copy into an unlabeled draft")
            command.add_argument("--field", action="append", nargs=2, metavar=("NAME", "POINTER"),
                                 help="map an output name to a JSON Pointer in the sample (repeatable)")
        if name == "trial-report":
            command.add_argument("directory", help="directory containing artifact.json and suite.json")
        if name in ("compare-batch", "verify-batch-receipt"):
            command.add_argument("input", help="path to a UTF-8 JSON Lines file")
            command.add_argument("--rust-binary", required=True, help="path to a trusted local Rust worker")
            command.add_argument("--trace", help="path to the matching trace JSON")
            command.add_argument("--timeout", type=int, default=120, help="seconds allowed per invocation")
            if name == "compare-batch":
                command.add_argument("--artifact-sha256", help="trusted expected artifact commitment")
                command.add_argument("--rounds", type=int, default=5, help="paired rounds (default: 5)")
            else:
                command.add_argument("--receipt-sha256", help="trusted expected receipt commitment")
        if name == "qualify":
            command.add_argument("--policy-sha256", required=True, help="reviewer-supplied policy commitment")
            command.add_argument("--ledger", help="paired cost ledger JSON")
            command.add_argument("--review", help="independent review JSON")
            command.add_argument("--review-sha256", help="reviewer-supplied review commitment")
        if name in ("cost-template", "measure-costs"):
            command.add_argument("--report-sha256", required=True, help="trusted report commitment")
        if name == "cost-template":
            command.add_argument("--timing-rates", help="rates for measured execution and verification wall time")
            command.add_argument("--timing-rates-sha256", help="trusted timing rate document commitment")
            command.add_argument("--zero-costs", help="evidenced zero per-attempt categories by arm")
            command.add_argument("--zero-costs-sha256", help="trusted zero-cost declaration commitment")
        if name == "measure-costs":
            command.add_argument("--observations-sha256", required=True, help="trusted cost evidence commitment")
            mode = command.add_mutually_exclusive_group()
            mode.add_argument("--ledger-only", action="store_true", help="emit the ledger when coverage is complete")
            mode.add_argument("--coverage-only", action="store_true", help="report coverage by arm and cost category")
        if name == "drift":
            command.add_argument("--previous-sha256", required=True, help="trusted previous policy commitment")
            command.add_argument("--current-sha256", required=True, help="trusted current policy commitment")
            command.add_argument("--previous-cost", help="previous qualification receipt")
            command.add_argument("--current-cost", help="current qualification receipt")
        if name == "demo":
            command.add_argument("--output-dir", help="save evidence in a new directory")
            command.add_argument("--repeats", type=int, default=3)
            command.add_argument("--format", choices=("auto", "json", "text"), default="auto",
                                 help="text on a terminal and JSON in pipelines by default")
        if name in ("try", "check-recipe", "scaffold-webhook"):
            command.add_argument("--output-dir", help="export the workflow and check results to a new directory")
        if name == "scaffold-webhook":
            command.add_argument("--summary", action="store_true",
                                 help="report aggregate counts without case names, field names, or values")
        if name in ("catalog", "try", "check-recipe"):
            command.add_argument("--format", choices=("auto", "json", "text"), default="auto")
        if name == "compile":
            command.add_argument("--passes", choices=PASSES, nargs="*", default=PASSES)
        if name == "evaluate":
            command.add_argument("--repeats", type=int, default=7)
            command.add_argument("--oracle", choices=("exact", "exact-json", "verify-anything"), default="exact")
    return parser


def _read_webhook_sample(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise Invalid("input must be UTF-8 text within the byte budget")
    try:
        return raw.decode("utf-8")
    except UnicodeError as exc:
        raise Invalid("input must be UTF-8 text within the byte budget") from exc


def _dispatch(args):
    if args.command == "compare-workflows":
        from .batch import compare_workflows

        baseline = load(args.baseline)
        candidate = load(args.candidate)
        left = prepare_artifact(baseline, expected_sha256=args.baseline_sha256,
                                trace=load(args.baseline_trace) if args.baseline_trace else None)
        right = prepare_artifact(candidate, expected_sha256=args.candidate_sha256,
                                 trace=load(args.candidate_trace) if args.candidate_trace else None)
        source = nullcontext(sys.stdin.buffer) if args.input == "-" else Path(args.input).open("rb")
        with source as stream:
            report, code = compare_workflows(stream, left, right, raw_input=args.input_format == "raw",
                                             expected_input_sha256=args.input_sha256)
        return {**report, "baseline_sha256": baseline["sha256"], "candidate_sha256": candidate["sha256"]}, code
    if args.command == "trial-report":
        from .trial import trial_report

        return trial_report(args.directory)
    if args.command == "check-recipe":
        from .catalog import check_recipe

        return check_recipe(load(args.document), args.output_dir)
    if args.command == "scaffold-webhook":
        from .webhook import scaffold_webhook, scaffold_summary

        report, code = scaffold_webhook(load(args.spec), args.output_dir)
        return (scaffold_summary(report) if args.summary else report), code
    if args.command == "inspect-webhook":
        from .webhook import inspect_webhook

        return inspect_webhook(_read_webhook_sample(args.input)), 0
    if args.command == "profile-webhook":
        from .webhook import profile_webhook

        spec = load(args.spec)
        source = nullcontext(sys.stdin.buffer) if args.input == "-" else Path(args.input).open("rb")
        with source as stream:
            return profile_webhook(spec, stream, alias_conflicts=args.alias_conflicts)
    if args.command in ("catalog", "try"):
        from .catalog import catalog, try_recipe

        return (catalog(), 0) if args.command == "catalog" else try_recipe(args.recipe, args.output_dir)
    if args.command == "compare-batch":
        from .compare_batch import compare_batch

        return compare_batch(args.artifact, args.input, args.rust_binary, trace=args.trace,
                             expected_sha256=args.artifact_sha256, rounds=args.rounds, timeout=args.timeout)
    if args.command == "verify-batch-receipt":
        from .compare_batch import verify_batch_receipt

        return verify_batch_receipt(args.receipt, args.artifact, args.input, args.rust_binary, trace=args.trace,
                                    receipt_sha256=args.receipt_sha256, timeout=args.timeout)
    if args.command == "schema":
        from .schema import webhook_schema, workflow_schema

        return (webhook_schema() if args.webhook else workflow_schema()), 0
    if args.command == "inspect":
        return inspect_workflow(parse(load(args.workflow)), load(args.trace) if args.trace else None), 0
    if args.command == "demo":
        from .demo import run_demo

        result = run_demo(args.output_dir, repeats=args.repeats)
        return result, 4 if result["decision"] == "REJECT" else 0
    if args.command == "trace":
        trace = capture(parse(load(args.workflow)), load(args.input))
        return trace, (0 if trace["status"] == "ok" else 3)
    if args.command == "compile":
        trace = load(args.trace) if args.trace else None
        return compile_workflow(parse(load(args.workflow)), trace, args.passes), 0
    if args.command == "digest":
        return {"sha256": digest(load(args.document, limit=MAX_REPORT))}, 0
    if args.command in ("run", "rollback", "verify"):
        artifact = load(args.artifact)
        trace = load(args.trace) if args.command == "verify" and args.trace else None
        candidate, baseline = compile_plan(artifact, expected_sha256=args.artifact_sha256, trace=trace)
        if args.command == "verify":
            return {"status": "ok", "sha256": artifact["sha256"],
                    "provided_trace_checked": trace is not None,
                    "candidate_sha256": artifact["manifest"]["candidate_sha256"]}, 0
        value = load(args.input)
        outcome = (execute(baseline, value) if args.command == "rollback"
                   else run_workflow(candidate, baseline, value))
        return asdict(outcome), (0 if outcome.status == "ok" else 3)
    if args.command == "check-suite":
        from .checks import check_suite, summarize_checks

        trace = load(args.trace) if args.trace else None
        suite = load(args.suite, limit=MAX_REPORT)
        result = check_suite(load(args.artifact), suite, artifact_sha256=args.artifact_sha256,
                             suite_sha256=args.suite_sha256, trace=trace)
        if args.summary:
            result = {"version": result["version"], "scope": result["scope"], **summarize_checks(result, suite)}
        return result, 0 if result["status"] == "match" else 4
    if args.command == "evaluate":
        trace = load(args.trace) if args.trace else None
        oracle = None
        if args.oracle != "exact":
            from .oracle import make_oracle
            oracle = make_oracle(args.oracle)
        report = evaluate(load(args.artifact), load(args.suite), trace=trace, repeats=args.repeats,
                          oracle=oracle)
        return report, {"REJECT": 4, "INCONCLUSIVE": 3}[report["decision"]]
    if args.command == "cost-template":
        for flag, path, pin in (("timing-rates", args.timing_rates, args.timing_rates_sha256),
                                ("zero-costs", args.zero_costs, args.zero_costs_sha256)):
            if (path is None) != (pin is None):
                raise Invalid(f"supply both --{flag} and --{flag}-sha256")
        return cost_template(load(args.report, limit=MAX_REPORT), report_sha256=args.report_sha256,
                             timing_rates=load(args.timing_rates) if args.timing_rates else None,
                             timing_rates_sha256=args.timing_rates_sha256,
                             zero_costs=load(args.zero_costs) if args.zero_costs else None,
                             zero_costs_sha256=args.zero_costs_sha256), 0
    if args.command == "measure-costs":
        result = build_ledger(load(args.report, limit=MAX_REPORT), load(args.observations, limit=MAX_REPORT),
                              report_sha256=args.report_sha256, observations_sha256=args.observations_sha256,
                              coverage_only=args.coverage_only)
        if args.ledger_only and result["ledger"] is not None:
            return result["ledger"], 0 if result["status"] == "measured" else 3
        return result, 0 if result["status"] == "measured" else 3
    if args.command == "sensitivity":
        scenario = load(args.scenario)
        fields(scenario, "baseline candidate investment maintenance volume")
        result = sensitivity(**scenario)
        return result, {"PASS": 0, "FAIL": 4, "INCONCLUSIVE": 3}[result["decision"]]
    if args.command == "qualify":
        result = qualify(load(args.report, limit=MAX_REPORT), load(args.policy),
                         policy_sha256=args.policy_sha256,
                         ledger=load(args.ledger, limit=MAX_REPORT) if args.ledger else None,
                         review=load(args.review) if args.review else None,
                         review_sha256=args.review_sha256)
        return result, {"ACCEPT": 0, "REJECT": 4, "INCONCLUSIVE": 3}[result["decision"]]
    if args.command == "drift":
        result = compare_windows(load(args.previous, limit=MAX_REPORT), load(args.current, limit=MAX_REPORT),
                                 load(args.previous_policy), load(args.current_policy),
                                 previous_sha256=args.previous_sha256, current_sha256=args.current_sha256,
                                 previous_cost=load(args.previous_cost) if args.previous_cost else None,
                                 current_cost=load(args.current_cost) if args.current_cost else None)
        return result, {"CLEAR": 0, "FREEZE": 4, "INCONCLUSIVE": 3}[result["decision"]]
    return summarize(load(args.ledger)), 0


def _run_batch(args):
    from .batch import stream_batch

    if args.input_format == "raw" and args.rust_binary is not None:
        raise Invalid("the Rust batch worker requires --input-format json-string")
    candidate, baseline = compile_plan(load(args.artifact), expected_sha256=args.artifact_sha256,
                                       trace=load(args.trace) if args.trace else None)
    runner = prepare_plan(candidate, baseline)
    worker = None
    if args.rust_binary is not None:
        from .rust_batch import stream_rust_batch, verify_worker

        worker = verify_worker(args.rust_binary, candidate)
    source = nullcontext(sys.stdin.buffer) if args.input == "-" else Path(args.input).open("rb")
    target = nullcontext(sys.stdout.buffer) if args.output is None else new_output(args.output)
    with source as input_stream, target as output_stream:
        if worker is None:
            refused = stream_batch(input_stream, output_stream, runner, flush=args.output is None,
                                   raw_input=args.input_format == "raw")
        else:
            refused = stream_rust_batch(input_stream, output_stream, runner, worker, flush=args.output is None)
        output_stream.flush()
    return 3 if refused else 0


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "run-batch":
            return _run_batch(args)
        if args.command == "init-webhook":
            from .webhook import draft_webhook, webhook_template

            if (args.sample is None) != (args.field is None):
                raise Invalid("--sample and at least one --field must be supplied together")
            template = (webhook_template() if args.sample is None else
                        draft_webhook(_read_webhook_sample(args.sample), args.field))
            if args.output:
                write_new_bytes(args.output, template)
            else:
                sys.stdout.buffer.write(template)
            return 0
        result, code = _dispatch(args)
        if args.output:
            write_new(args.output, result)
        elif args.command == "inspect-webhook":
            sys.stdout.buffer.write((json.dumps(result, indent=2) + "\n").encode("ascii"))
        elif args.command in ("demo", "catalog", "try", "check-recipe") and (
            args.format == "text" or (args.format == "auto" and sys.stdout.isatty())
        ):
            if args.command == "demo":
                from .demo_report import render_text
            else:
                from .catalog import render_text

            sys.stdout.buffer.write(render_text(result).encode("utf-8"))
        else:
            sys.stdout.buffer.write(encode(result) + b"\n")
    except KeyboardInterrupt:
        if args.command not in ("run-batch", "profile-webhook", "compare-workflows", "compare-batch",
                                "verify-batch-receipt"):
            raise
        return 130
    except (Invalid, OSError) as exc:
        message = str(exc) if isinstance(exc, Invalid) else (exc.strerror or "I/O failure")
        error = {"status": "error", "reason": message}
        if isinstance(exc, WorkflowValidationError) and not (args.command == "scaffold-webhook" and args.summary):
            error["pointer"] = exc.pointer
        sys.stderr.buffer.write(encode(error) + b"\n")
        return 2
    return code
