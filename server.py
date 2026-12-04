from fastmcp import FastMCP
from tools.products import register_product_tools
from tools.posts import register_post_tools

mcp = FastMCP("DummyJSON MCP Server")

# Register all six MCP tools
register_product_tools(mcp)
register_post_tools(mcp)