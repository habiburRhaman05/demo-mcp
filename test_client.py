import asyncio
import os

from dotenv import load_dotenv

load_dotenv()

from fastmcp import Client

MCP_URL = os.getenv("MCP_BASE_URL", "http://localhost:8000/mcp")

TOOL_CALLS = {
    "get_products": {"limit": 5},
    "get_product_details": {"product_id": 1},
    "search_products": {"query": "phone"},
    "get_posts": {"limit": 5},
    "get_post_details": {"post_id": 1},
    "search_posts": {"query": "technology"},
}


async def main():
    async with Client(MCP_URL, auth="oauth") as client:
        tools = await client.list_tools()
        for tool in tools:
            print(tool.name)

        for name, arguments in TOOL_CALLS.items():
            result = await client.call_tool(name, arguments)
            print(f"{name}: {result.data}")


if __name__ == "__main__":
    asyncio.run(main())