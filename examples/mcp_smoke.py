"""Exercise the optional server through an actual MCP stdio session."""
import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from distillanything.compiler import compile_workflow
from distillanything.runtime import capture
from examples.benchmark import workflow


async def main():
    source = workflow("text_normalization")
    text = " A\r\nB\r"
    artifact = compile_workflow(source, capture(source, text))
    parameters = StdioServerParameters(command=sys.executable,
                                       args=["-m", "distillanything.mcp_server"])
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            assert {tool.name for tool in listed.tools} == {"validate_workflow", "run_artifact"}
            response = await session.call_tool("validate_workflow", {"workflow": source.document()})
            assert not response.isError and response.structuredContent["status"] == "ok"
            response = await session.call_tool("run_artifact", {"artifact": artifact, "input_text": text})
            assert not response.isError and response.structuredContent["value"] == "A\nB"
            artifact["sha256"] = "0" * 64
            response = await session.call_tool("run_artifact", {"artifact": artifact, "input_text": text})
            assert response.structuredContent["status"] == "error"


if __name__ == "__main__":
    asyncio.run(main())
