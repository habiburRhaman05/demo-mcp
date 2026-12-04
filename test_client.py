import asyncio
from fastmcp import Client


async def main():

    async with Client(
        "http://127.0.0.1:8000/mcp"
    ) as client:

        print("MCP connected successfully!")

        tools = await client.list_tools()

        print("\nAvailable tools:")

        for tool in tools:
            print(f"- {tool.name}")

        result = await client.call_tool(
            "get_products",
            {"limit": 2}
        )

        print("\nResult:")
        print(result.data)


if __name__ == "__main__":
    asyncio.run(main())