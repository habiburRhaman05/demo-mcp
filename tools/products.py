from fastmcp import FastMCP
from api_client import fetch_data


def register_product_tools(mcp: FastMCP):

    @mcp.tool
    async def get_products(
        limit: int = 10,
        skip: int = 0
    ) -> dict:
        """Get a paginated list of products."""

        return await fetch_data(
            "/products",
            {"limit": limit, "skip": skip}
        )


    @mcp.tool
    async def get_product_details(
        product_id: int
    ) -> dict:
        """Get detailed information about a product by ID."""

        return await fetch_data(
            f"/products/{product_id}"
        )


    @mcp.tool
    async def search_products(
        query: str
    ) -> dict:
        """Search products by keyword."""

        return await fetch_data(
            "/products/search",
            {"q": query}
        )