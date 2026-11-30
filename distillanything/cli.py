"""Command-line driver for capture, compilation, execution and replay."""
import argparse
import sys
from dataclasses import asdict

from .codec import Invalid, encode, load, write_new
from .compiler import PASSES, compile_workflow, run
from .economics import summarize
from .evaluate import evaluate
from .ir import parse
from .runtime import capture, execute


def _parser():
    parser = argparse.ArgumentParser(prog="distill", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, args, help_text in (
        ("trace", ("workflow", "input"), "capture a digest-only execution trace"),
        ("compile", ("workflow",), "compile a versioned workflow artifact"),
        ("run", ("artifact", "input"), "execute a compiled workflow"),
        ("rollback", ("artifact", "input"), "execute the artifact's baseline"),
        ("evaluate", ("artifact", "suite"), "compare paired outcomes against supplied labels"),
        ("economics", ("ledger",), "summarize cost per independently accepted outcome"),
    ):
        command = commands.add_parser(name, help=help_text)
        for arg in args:
            command.add_argument(arg, help="path to a JSON document")
        command.add_argument("-o", "--output", help="publish to a new JSON file")
        if name in ("compile", "evaluate"):
            command.add_argument("--trace", help="path to matching trace JSON")
        if name == "compile":
            command.add_argument("--passes", choices=PASSES, nargs="*", default=PASSES)
        if name == "evaluate":
            command.add_argument("--repeats", type=int, default=7)
    return parser


def _dispatch(args):
    if args.command == "trace":
        trace = capture(parse(load(args.workflow)), load(args.input))
        return trace, (0 if trace["status"] == "ok" else 3)
    if args.command == "compile":
        trace = load(args.trace) if args.trace else None
        return compile_workflow(parse(load(args.workflow)), trace, args.passes), 0
    if args.command in ("run", "rollback"):
        artifact, value = load(args.artifact), load(args.input)
        if args.command == "rollback":
            from .compiler import compile_plan
            _, baseline = compile_plan(artifact)
            outcome = execute(baseline, value)
        else:
            outcome = run(artifact, value)
        return asdict(outcome), (0 if outcome.status == "ok" else 3)
    if args.command == "evaluate":
        trace = load(args.trace) if args.trace else None
        report = evaluate(load(args.artifact), load(args.suite), trace=trace, repeats=args.repeats)
        return report, {"REJECT": 4, "INCONCLUSIVE": 3}[report["decision"]]
    return summarize(load(args.ledger)), 0


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result, code = _dispatch(args)
        if args.output:
            write_new(args.output, result)
        else:
            sys.stdout.buffer.write(encode(result) + b"\n")
    except (Invalid, OSError) as exc:
        message = str(exc) if isinstance(exc, Invalid) else (exc.strerror or "I/O failure")
        sys.stderr.buffer.write(encode({"status": "error", "reason": message}) + b"\n")
        return 2
    return code
