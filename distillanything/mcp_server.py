"""Optional stdio MCP server for in-memory operations."""
from dataclasses import asdict
from io import BytesIO
from typing import Any

from .catalog import catalog, try_recipe
from .checks import check_suite as replay_suite, summarize_checks
from .codec import MAX_DOCUMENT, Invalid, decode, encode
from .compiler import compile_plan
from .ir import WorkflowValidationError, parse
from .runtime import run_workflow
from .webhook import inspect_webhook as inspect_sample
from .webhook import profile_webhook as profile_sample
from .webhook import scaffold_webhook, webhook_template


def main():
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP("Distill Anything")
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read_only)
    def list_recipes() -> dict[str, Any]:
        """List the bundled offline workflow recipes and their example counts."""
        return catalog()

    @server.tool(annotations=read_only)
    def prepare_recipe(name: str) -> dict[str, Any]:
        """Check a bundled recipe and return its artifact and label suite when every example matches."""
        try:
            report, _ = try_recipe(name, include_artifact=True)
            return report
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def get_webhook_template() -> dict[str, Any]:
        """Return an editable spec with typed fields and labeled webhook examples."""
        return decode(webhook_template())

    @server.tool(annotations=read_only)
    def inspect_webhook(input_text: str) -> dict[str, Any]:
        """List usable typed selectors in one JSON object without returning its values."""
        try:
            return {"status": "ok", **inspect_sample(input_text)}
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def profile_webhook(spec: dict[str, Any], input_jsonl: str, alias_conflicts: bool = False) -> dict[str, Any]:
        """Count selector coverage over raw JSON Lines supplied as UTF-8 text."""
        try:
            encoded_spec = encode(spec, limit=MAX_DOCUMENT)
            remaining = MAX_DOCUMENT - len(encoded_spec)
            if len(input_jsonl) > remaining:
                raise Invalid("webhook profiling request exceeds the byte limit")
            try:
                raw = input_jsonl.encode("utf-8")
            except UnicodeError as exc:
                raise Invalid("webhook profiling input must be UTF-8 text") from exc
            if len(raw) > remaining:
                raise Invalid("webhook profiling request exceeds the byte limit")
            report, code = profile_sample(decode(encoded_spec), BytesIO(raw), alias_conflicts=alias_conflicts)
            return {"status": "ok" if code == 0 else "inconclusive", **report}
        except WorkflowValidationError as exc:
            return {"status": "error", "reason": str(exc), "pointer": exc.pointer}
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def prepare_webhook(spec: dict[str, Any]) -> dict[str, Any]:
        """Build a workflow from an in-memory spec and return an artifact if all labels match."""
        try:
            bounded = decode(encode(spec, limit=MAX_DOCUMENT))
            report, _ = scaffold_webhook(bounded, include_artifact=True)
            return report
        except WorkflowValidationError as exc:
            return {"status": "error", "reason": str(exc), "pointer": exc.pointer}
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def validate_workflow(workflow: dict[str, Any]) -> dict[str, Any]:
        """Validate a supplied v1 workflow without reading or writing files."""
        try:
            if len(encode(workflow)) > MAX_DOCUMENT:
                raise Invalid("workflow exceeds byte limit")
            result = parse(workflow)
            return {"status": "ok", "workflow": result.name, "operation_count": len(result.nodes),
                    "permissions": []}
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def run_artifact(artifact: dict[str, Any], input_text: str,
                     artifact_sha256: str | None = None) -> dict[str, Any]:
        """Execute a bounded artifact on supplied UTF-8 text with an optional expected SHA-256."""
        try:
            if len(encode(artifact)) > MAX_DOCUMENT:
                raise Invalid("artifact exceeds byte limit")
            candidate, baseline = compile_plan(artifact, expected_sha256=artifact_sha256)
            return asdict(run_workflow(candidate, baseline, input_text))
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    @server.tool(annotations=read_only)
    def check_suite(artifact: dict[str, Any], suite: dict[str, Any], artifact_sha256: str | None = None,
                    suite_sha256: str | None = None) -> dict[str, Any]:
        """Replay exact outputs and expected refusals, returning counts without IDs or values."""
        try:
            encoded_artifact = encode(artifact, limit=MAX_DOCUMENT)
            encoded_suite = encode(suite, limit=MAX_DOCUMENT - len(encoded_artifact))
            bounded_suite = decode(encoded_suite)
            report = replay_suite(decode(encoded_artifact), bounded_suite, artifact_sha256=artifact_sha256,
                                  suite_sha256=suite_sha256)
            return {"version": report["version"], "scope": report["scope"], **summarize_checks(report, bounded_suite)}
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
