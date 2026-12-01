"""Exercise the optional server through an actual MCP stdio session."""
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from distillanything.codec import digest, load
from distillanything.compiler import compile_workflow
from distillanything.ir import parse
from distillanything.runtime import capture


async def main():
    fixture = Path(__file__).resolve().with_name("workflows") / "normalize-lines.workflow.json"
    source = parse(load(fixture))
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
            "get_webhook_template", "inspect_webhook", "profile_webhook", "prepare_webhook",
            "check_suite",
        }
        response = await session.call_tool("list_recipes", {})
        assert not response.isError and "webhook-priority" in {
            row["name"] for row in response.structuredContent["recipes"]
        }
        response = await session.call_tool("prepare_recipe", {"name": "webhook-priority"})
        recipe = response.structuredContent
        assert not response.isError and recipe["status"] == "match"
        assert recipe["artifact"]["sha256"] == recipe["artifact_sha256"]
        response = await session.call_tool("check_suite", {"artifact": recipe["artifact"], "suite": recipe["suite"],
                                                            "artifact_sha256": recipe["artifact_sha256"]})
        assert not response.isError and response.structuredContent["status"] == "match"
        assert response.structuredContent["matched_refusals"] == 2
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
        spec["fields"]["draft"]["aliases"] = ["/is_draft"]
        sample = '{"number":42,"pull_request":{"draft":false,"base":{"ref":"private_branch"}},"is_draft":true}'
        response = await session.call_tool("inspect_webhook", {"input_text": sample})
        assert not response.isError and response.structuredContent["status"] == "ok"
        assert {"pointer": "/pull_request/draft", "type": "boolean"} in response.structuredContent["fields"]
        assert "private_branch" not in json.dumps(response.structuredContent)
        response = await session.call_tool("inspect_webhook", {"input_text": '{"number":1,"number":2}'})
        assert not response.isError and response.structuredContent["status"] == "error"
        response = await session.call_tool("profile_webhook", {
            "spec": spec, "alias_conflicts": True,
            "input_jsonl": sample + "\n" +
            '{"number":43,"pull_request":{"base":{"ref":"private_branch"}},"is_draft":true}\n' +
            '{"number":44,"pull_request":{"draft":null,"base":{"ref":"private_branch"}},"is_draft":true}\n',
        })
        profile = response.structuredContent
        assert not response.isError and profile["status"] == "inconclusive"
        assert (profile["ready"], profile["blocked"]) == (2, 1)
        assert profile["fields"]["draft"]["matched_by_path"] == [1, 1]
        assert profile["fields"]["draft"]["conflicting_by_path"] == [0, 1]
        assert "private_branch" not in json.dumps(profile)
        response = await session.call_tool("profile_webhook", {"spec": {**spec, "version": 0}, "input_jsonl": sample})
        assert response.structuredContent["status"] == "error" and response.structuredContent["pointer"] == "/version"
        response = await session.call_tool("profile_webhook", {"spec": spec, "input_jsonl": "é" * 1_000_000})
        assert not response.isError and response.structuredContent == {
            "status": "error", "reason": "webhook profiling request exceeds the byte limit",
        }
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
        suite = {"version": 1, "workflow": spec["name"], "cases": [
            {"id": "private_case", "cluster": "private_cluster", "split": "regression", "critical": False,
             "supported": True, "input": sample,
             "expected": {"number": 42, "draft": False, "base_branch": "private_branch"}},
            {"id": "private_refusal", "cluster": "private_invalid", "split": "regression", "critical": False,
             "supported": False, "input": "{}", "expected": None},
        ]}
        check = {"artifact": webhook["artifact"], "artifact_sha256": webhook["artifact_sha256"],
                 "suite": suite, "suite_sha256": digest(suite)}
        response = await session.call_tool("check_suite", check)
        assert not response.isError and response.structuredContent == {
            "version": 1, "scope": "exact checks on supplied labels", "status": "match",
            "examples": 2, "matched_outputs": 1, "matched_refusals": 1,
        }
        suite["cases"][0]["expected"]["draft"] = 0
        response = await session.call_tool("check_suite", check)
        assert response.structuredContent["status"] == "error"
        check["suite_sha256"] = digest(suite)
        response = await session.call_tool("check_suite", check)
        assert response.structuredContent["status"] == "mismatch"
        assert response.structuredContent["matched_outputs"] == 0
        assert "private" not in json.dumps(response.structuredContent)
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
