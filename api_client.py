import httpx

BASE_URL = "https://dummyjson.com"


async def fetch_data(
    endpoint: str,
    params: dict | None = None
):
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=30.0
    ) as client:

        response = await client.get(
            endpoint,
            params=params
        )

        response.raise_for_status()

        return response.json()