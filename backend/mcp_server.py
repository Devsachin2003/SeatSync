"""One stdio child per active case. No DB connection, model, credentials or HTTP listener."""
import asyncio
import os

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import TypeAdapter

from backend.evidence import TOOLS, Evidence


async def serve():
    rows = TypeAdapter(list[Evidence]).validate_json(os.environ.pop("SEATSYNC_SCOPE"))
    if ([r.source for r in rows] != list(TOOLS.values())
            or len({(r.case_id, r.account_id, r.feature_key) for r in rows}) != 1):
        raise ValueError("Expected one case")
    scope = {r.source: r for r in rows}
    server = Server("seatsync")

    @server.list_tools()
    async def definitions() -> list[types.Tool]:
        return [types.Tool(
            name=name, description=f"Read the active case's simulated {source} observation.",
            inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
            outputSchema=Evidence.model_json_schema(),
            annotations=types.ToolAnnotations(readOnlyHint=True, openWorldHint=False),
        ) for name, source in TOOLS.items()]

    @server.call_tool()
    async def read(name: str, arguments: dict):
        if name not in TOOLS or arguments:
            raise ValueError("Only the two parameterless case reads are supported")
        return scope[TOOLS[name]].model_dump(mode="json")

    async with stdio_server() as streams:
        await server.run(*streams, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve())
