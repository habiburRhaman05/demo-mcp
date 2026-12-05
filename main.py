from fastapi import FastAPI
from auth import MCP_HOST, MCP_ORIGIN
from server import mcp

mcp_app = mcp.http_app(
    path="/mcp",
    host_origin_protection=True,
    allowed_hosts=[MCP_HOST],
    allowed_origins=[MCP_ORIGIN],
)

app = FastAPI(
    title="DummyJSON MCP API",
    version="1.0.0",
    lifespan=mcp_app.lifespan,
    telemetry={
        "tracing": False,
        "metrics": False,
        "logs": False,
    },
)


@app.get("/")
async def root():
    return {
        "status": "running",
        "mcp_endpoint": "/mcp"
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}


# Mount last so existing FastAPI routes keep precedence while FastMCP serves
# the MCP endpoint, OAuth operations, and discovery metadata.
app.mount("/", mcp_app)