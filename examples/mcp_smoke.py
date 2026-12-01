"""Exercise the optional server through an actual MCP stdio session."""
import asyncio
import sys
from contextlib import AsyncExitStack
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from distillanything.compiler import compile_workflow
from distillanything.runtime import capture
from examples.benchmark import workflow


async def main():
    source = workflow("text_normalization")
    text = " A\r\nB\r"
    artifact = compile_workflow(source, capture(source, text))
    async with AsyncExitStack() as stack:
        directory = stack.enter_context(TemporaryDirectory(prefix="distill-mcp-smoke-"))
        parameters = StdioServerParameters(command=sys.executable, cwd=directory,
                                           args=["-I", "-m", "distillanything.mcp_server"])
        read, write = await stack.enter_async_context(stdio_client(parameters))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = await session.list_tools()
        assert {tool.name for tool in listed.tools} == {
            "validate_workflow", "run_artifact", "list_recipes", "prepare_recipe",
            "get_webhook_template", "prepare_webhook",
        }
        response = await session.call_tool("list_recipes", {})
        assert not response.isError and "webhook-priority" in {
            row["name"] for row in response.structuredContent["recipes"]
        }
        response = await session.call_tool("prepare_recipe", {"name": "webhook-priority"})
        recipe = response.structuredContent
        assert not response.isError and recipe["status"] == "match"
        assert recipe["artifact"]["sha256"] == recipe["artifact_sha256"]
        inputs = {"artifact": recipe["artifact"], "artifact_sha256": recipe["artifact_sha256"],
                  "input_text": '{"payload":{"tickets":[{"priority":"  URGENT "}]}}'}
        response = await session.call_tool("run_artifact", inputs)
        assert not response.isError and response.structuredContent["value"] == "urgent"
        inputs["artifact_sha256"] = "0" * 64
        response = await session.call_tool("run_artifact", inputs)
        assert response.structuredContent["status"] == "error"
        response = await session.call_tool("prepare_recipe", {"name": "../unknown"})
        assert response.structuredContent["status"] == "error" and "artifact" not in response.structuredContent
        response = await session.call_tool("get_webhook_template", {})
        assert not response.isError
        spec = response.structuredContent
        spec["name"] = "my_pull_request"
        spec["examples"][0]["input"]["number"] = 101
        spec["examples"][0]["expected"]["number"] = 101
        response = await session.call_tool("prepare_webhook", {"spec": spec})
        webhook = response.structuredContent
        assert not response.isError and webhook["status"] == "match"
        assert webhook["artifact"]["sha256"] == webhook["artifact_sha256"]
        response = await session.call_tool("run_artifact", {
            "artifact": webhook["artifact"], "artifact_sha256": webhook["artifact_sha256"],
            "input_text": '{"number":102,"pull_request":{"draft":false,"base":{"ref":"main"}}}',
        })
        assert not response.isError and response.structuredContent["value"] == {
            "number": 102, "draft": False, "base_branch": "main",
        }
        spec["examples"][0]["expected"]["number"] = 100
        response = await session.call_tool("prepare_webhook", {"spec": spec})
        assert not response.isError and response.structuredContent["status"] == "mismatch"
        assert "artifact" not in response.structuredContent
        spec["version"] = 0
        response = await session.call_tool("prepare_webhook", {"spec": spec})
        assert response.structuredContent["status"] == "error" and "artifact" not in response.structuredContent
        assert response.structuredContent["pointer"] == "/version"
        response = await session.call_tool("validate_workflow", {"workflow": source.document()})
        assert not response.isError and response.structuredContent["status"] == "ok"
        response = await session.call_tool("run_artifact", {"artifact": artifact, "input_text": text})
        assert not response.isError and response.structuredContent["value"] == "A\nB"
        artifact["sha256"] = "0" * 64
        response = await session.call_tool("run_artifact", {"artifact": artifact, "input_text": text})
        assert response.structuredContent["status"] == "error"


if __name__ == "__main__":
    asyncio.run(main())
