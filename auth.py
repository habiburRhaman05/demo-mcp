import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()

from fastmcp.server.auth.oidc_proxy import OIDCProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier


def _required_environment_variable(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


MCP_BASE_URL = _required_environment_variable("MCP_BASE_URL").rstrip("/")
_mcp_url = urlsplit(MCP_BASE_URL)
if (
    _mcp_url.scheme not in {"http", "https"}
    or not _mcp_url.netloc
    or _mcp_url.path != "/mcp"
    or _mcp_url.query
    or _mcp_url.fragment
):
    raise ValueError("MCP_BASE_URL must be an absolute URL ending in /mcp")

MCP_ORIGIN = f"{_mcp_url.scheme}://{_mcp_url.netloc}"
MCP_HOST = _mcp_url.hostname

KEYCLOAK_BASE_URL = _required_environment_variable("KEYCLOAK_BASE_URL").rstrip("/")
KEYCLOAK_REALM = _required_environment_variable("KEYCLOAK_REALM")
KEYCLOAK_CLIENT_ID = _required_environment_variable("KEYCLOAK_CLIENT_ID")
KEYCLOAK_CLIENT_SECRET = _required_environment_variable("KEYCLOAK_CLIENT_SECRET")
JWT_SIGNING_KEY = _required_environment_variable("JWT_SIGNING_KEY")
MCP_REQUIRED_SCOPE = os.getenv("MCP_REQUIRED_SCOPE", "mcp:access")

_keycloak_url = urlsplit(KEYCLOAK_BASE_URL)
if (
    _keycloak_url.scheme not in {"http", "https"}
    or not _keycloak_url.netloc
    or _keycloak_url.path
    or _keycloak_url.query
    or _keycloak_url.fragment
):
    raise ValueError("KEYCLOAK_BASE_URL must be an absolute origin URL")

KEYCLOAK_ISSUER = f"{KEYCLOAK_BASE_URL}/realms/{KEYCLOAK_REALM}"
token_verifier = JWTVerifier(
    jwks_uri=(
        f"{KEYCLOAK_BASE_URL}/realms/{KEYCLOAK_REALM}/"
        "protocol/openid-connect/certs"
    ),
    issuer=KEYCLOAK_ISSUER,
    audience=KEYCLOAK_CLIENT_ID,
    required_scopes=[MCP_REQUIRED_SCOPE],
)

auth = OIDCProxy(
    config_url=(
        f"{KEYCLOAK_BASE_URL}/realms/{KEYCLOAK_REALM}/.well-known/"
        "openid-configuration"
    ),
    client_id=KEYCLOAK_CLIENT_ID,
    client_secret=KEYCLOAK_CLIENT_SECRET,
    token_verifier=token_verifier,
    base_url=MCP_ORIGIN,
    valid_scopes=[
        MCP_REQUIRED_SCOPE,
        "openid",
        "profile",
        "email",
        "offline_access",
    ],
    jwt_signing_key=JWT_SIGNING_KEY,
    redirect_path="/auth/callback",
)
