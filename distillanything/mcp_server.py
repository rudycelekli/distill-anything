"""Optional stdio MCP server for in-memory operations."""
from dataclasses import asdict
from typing import Any

from .catalog import catalog, try_recipe
from .codec import MAX_DOCUMENT, Invalid, encode
from .compiler import compile_plan
from .ir import parse
from .runtime import run_workflow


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
        """Check a bundled recipe's examples and return its artifact only when every example matches."""
        try:
            report, _ = try_recipe(name, include_artifact=True)
            return report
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

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
