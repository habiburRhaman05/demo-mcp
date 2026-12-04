from fastmcp import FastMCP
from api_client import fetch_data


def register_post_tools(mcp: FastMCP):

    @mcp.tool
    async def get_posts(
        limit: int = 10,
        skip: int = 0
    ) -> dict:
        """Get a paginated list of posts."""

        return await fetch_data(
            "/posts",
            {"limit": limit, "skip": skip}
        )


    @mcp.tool
    async def get_post_details(
        post_id: int
    ) -> dict:
        """Get detailed information about a post by ID."""

        return await fetch_data(
            f"/posts/{post_id}"
        )


    @mcp.tool
    async def search_posts(
        query: str
    ) -> dict:
        """Search posts by keyword."""

        return await fetch_data(
            "/posts/search",
            {"q": query}
        )