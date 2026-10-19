"""Small local MCP client; no MetaRec-specific dispatch or writes."""

import argparse
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import TypeAdapter, ValidationError

from src.config import PROJECT_ROOT, get_db_path
from src.db.repository import json_text
from src.models.contracts import Timestamp
from src.models.search import (
    LocalPOIErrorV1, PROTOCOL_VERSION, SEARCH_RESPONSE_ADAPTER, TOOL_NAME,
    input_schema, output_schema, search_error,
)


class LocalMCPError(Exception):
    """Public client failures contain no raw server responses or tracebacks."""


class LocalPOIClient:
    """Reuse one stdio process/session for several calls via async with."""

    def __init__(self, db_path: str | Path | None = None, *, as_of: str | None = None):
        self.db_path = get_db_path(db_path)
        self.as_of = TypeAdapter(Timestamp).validate_python(as_of).isoformat() if as_of else None
        self._stack = None
        self._session = None
        self._tool = None

    async def __aenter__(self) -> "LocalPOIClient":
        self._stack = AsyncExitStack()
        try:
            args = ["-m", "src.mcp.server", "--db", str(self.db_path)]
            if self.as_of is not None:
                args += ["--as-of", self.as_of]
            parameters = StdioServerParameters(command=sys.executable, args=args, cwd=str(PROJECT_ROOT))
            read_stream, write_stream = await self._stack.enter_async_context(stdio_client(parameters))
            self._session = await self._stack.enter_async_context(
                ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=10)),
            )
            initialized = await self._session.initialize()
            if initialized.protocolVersion != PROTOCOL_VERSION:
                raise LocalMCPError("MCP protocol version does not match this client.")
            listing = await self._session.list_tools()
            if len(listing.tools) != 1 or listing.tools[0].name != TOOL_NAME:
                raise LocalMCPError("Expected local POI search tool was not advertised.")
            self._tool = listing.tools[0]
            if (json_text(self._tool.inputSchema) != json_text(input_schema()) or
                    json_text(self._tool.outputSchema) != json_text(output_schema())):
                raise LocalMCPError("MCP search schema does not match this client.")
            return self
        except BaseException:
            await self._stack.aclose()
            self._stack = None
            self._session = None
            raise

    async def __aexit__(self, *exc_info) -> None:
        try:
            if self._stack is not None:
                await self._stack.aclose()
        finally:
            self._stack = None
            self._session = None
            self._tool = None

    def tool(self) -> dict:
        if self._tool is None:
            raise LocalMCPError("Open the local MCP client before listing tools.")
        return self._tool.model_dump(mode="json", exclude_none=True)

    async def search(self, arguments: dict):
        if self._session is None:
            raise LocalMCPError("Open the local MCP client before searching.")
        try:
            result = await self._session.call_tool(TOOL_NAME, arguments=arguments)
            if result.structuredContent is None:
                raise LocalMCPError("MCP server did not return structured search data.")
            response = SEARCH_RESPONSE_ADAPTER.validate_python(result.structuredContent)
            if bool(result.isError) != isinstance(response, LocalPOIErrorV1):
                raise LocalMCPError("MCP error flag does not match its response.")
            text = [item.text for item in result.content if item.type == "text"]
            if len(text) != 1 or json.loads(text[0]) != response.model_dump(mode="json"):
                raise LocalMCPError("MCP text and structured search results differ.")
            return response
        except LocalMCPError:
            raise
        except Exception as exc:
            raise LocalMCPError("MCP search failed or returned invalid data.") from exc


async def _run(args) -> int:
    async with LocalPOIClient(args.db, as_of=args.as_of) as client:
        if args.command == "list-tools":
            print(json.dumps({"protocol_version": PROTOCOL_VERSION, "tools": [client.tool()]}, indent=2))
            return 0
        arguments = {"domain": args.domain, "limit": args.limit}
        if args.query is not None:
            arguments["query"] = args.query
        if args.lat is not None or args.lng is not None:
            arguments["center"] = {"latitude": args.lat, "longitude": args.lng}
        for key, value in (("radius_m", args.radius_m), ("min_rating", args.min_rating),
                           ("freshness_days", args.freshness_days)):
            if value is not None:
                arguments[key] = value
        if args.category:
            arguments["categories"] = args.category
        if args.source:
            arguments["sources"] = args.source
        response = await client.search(arguments)
        print(response.model_dump_json(indent=2))
        return 1 if isinstance(response, LocalPOIErrorV1) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover and call the local read-only MCP search tool")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("list-tools", "search"):
        sub = commands.add_parser(command)
        sub.add_argument("--db", type=Path)
        sub.add_argument("--as-of", help="Historical fixture clock passed to the local server")
        if command == "search":
            sub.add_argument("--domain", required=True, choices=["restaurant", "hotel", "attraction"])
            sub.add_argument("--query")
            sub.add_argument("--lat", type=float)
            sub.add_argument("--lng", type=float)
            sub.add_argument("--radius-m", type=int)
            sub.add_argument("--category", action="append")
            sub.add_argument("--source", action="append")
            sub.add_argument("--min-rating", type=float)
            sub.add_argument("--freshness-days", type=int)
            sub.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args))
    except ValidationError:
        response = search_error("INVALID_FILTER", "--as-of requires an ISO datetime with a timezone.")
    except LocalMCPError as exc:
        response = search_error("INTERNAL_ERROR", str(exc))
    except Exception:
        response = search_error("DB_UNAVAILABLE", "The local MCP server could not be started or contacted.", retryable=True)
    print(response.model_dump_json(indent=2))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
