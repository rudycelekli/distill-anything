"""Optional stdio MCP server for in-memory operations."""
from dataclasses import asdict
from typing import Any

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
    def run_artifact(artifact: dict[str, Any], input_text: str) -> dict[str, Any]:
        """Execute a supplied, bounded artifact against supplied UTF-8 text."""
        try:
            if len(encode(artifact)) > MAX_DOCUMENT:
                raise Invalid("artifact exceeds byte limit")
            candidate, baseline = compile_plan(artifact)
            return asdict(run_workflow(candidate, baseline, input_text))
        except Invalid as exc:
            return {"status": "error", "reason": str(exc)}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
