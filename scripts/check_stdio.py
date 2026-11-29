"""Offline smoke for a built distribution or container; no tool fetches media."""
import argparse
import json
from datetime import timedelta

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(command: str, arguments: list[str]) -> None:
    parameters = StdioServerParameters(command=command, args=arguments,
                                      env={"LLM_PROVIDER": "none", "STT_PROVIDER": "none"})
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as client:
            initialized = await client.initialize()
            assert initialized.serverInfo.name == "vidsight"
            assert initialized.serverInfo.version == "0.2.0"
            tools = await client.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "watch_video_overview", "analyze_video_segment", "ask_video_question"}
            result = await client.call_tool("watch_video_overview", {"url": "file:///invalid"})
            assert result.isError
            assert json.loads(result.content[0].text)["error"]["code"] == "ConfigurationError"
            await client.send_ping()
    print("PASS: stdio initialize, version, three tools, supervised error and ping (offline)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker", metavar="IMAGE")
    args = parser.parse_args()
    if args.docker:
        anyio.run(check, "docker", ["run", "--rm", "--network=none", "-i",
            "-e", "LLM_PROVIDER=none", "-e", "STT_PROVIDER=none", args.docker])
    else:
        anyio.run(check, "vidsight", ["--env-file", "/dev/null", "serve"])


if __name__ == "__main__":
    main()
