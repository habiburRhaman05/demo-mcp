from fastmcp import FastMCP

from tools.products import register_product_tools
from tools.posts import register_post_tools


mcp = FastMCP("DummyJSON MCP Server")


# Register all six tools
register_product_tools(mcp)
register_post_tools(mcp)


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=8000
    )