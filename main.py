from fastapi import FastAPI
from server import mcp

mcp_app = mcp.http_app(path="/mcp")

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


app.mount("/", mcp_app)