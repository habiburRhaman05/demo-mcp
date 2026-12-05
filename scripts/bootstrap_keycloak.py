import os
import time
from urllib.parse import urlsplit, urlunsplit

import httpx


def required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def wait_for_keycloak(client: httpx.Client, internal_url: str) -> None:
    parsed = urlsplit(internal_url)
    health_url = urlunsplit(
        (parsed.scheme, f"{parsed.hostname}:9000", "/health/ready", "", "")
    )
    deadline = time.monotonic() + 180
    last_error: Exception | None = None

    while time.monotonic() < deadline:
        try:
            response = client.get(health_url)
            if response.status_code == 200:
                return
        except (httpx.ConnectError, httpx.TimeoutException) as error:
            last_error = error
        time.sleep(2)

    raise RuntimeError("Keycloak did not become ready within 180 seconds") from last_error


def find_client(
    client: httpx.Client, admin_url: str, realm: str, client_id: str
) -> dict | None:
    response = client.get(
        f"{admin_url}/realms/{realm}/clients",
        params={"clientId": client_id},
    )
    response.raise_for_status()
    clients = response.json()
    return clients[0] if clients else None


def find_user(
    client: httpx.Client, admin_url: str, realm: str, username: str
) -> dict | None:
    response = client.get(
        f"{admin_url}/realms/{realm}/users",
        params={"username": username, "exact": "true"},
    )
    response.raise_for_status()
    users = response.json()
    return users[0] if users else None


def ensure_realm(client: httpx.Client, admin_url: str, realm: str) -> None:
    response = client.get(f"{admin_url}/realms/{realm}")
    if response.status_code == 200:
        return
    if response.status_code != 404:
        response.raise_for_status()

    response = client.post(
        f"{admin_url}/realms",
        json={
            "realm": realm,
            "enabled": True,
            "sslRequired": "external",
            "accessTokenLifespan": 300,
            "ssoSessionIdleTimeout": 1800,
        },
    )
    response.raise_for_status()


def ensure_client(
    client: httpx.Client,
    admin_url: str,
    realm: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict:
    configuration = {
        "clientId": client_id,
        "name": client_id,
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "clientAuthenticatorType": "client-secret",
        "secret": client_secret,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "redirectUris": [redirect_uri],
        "webOrigins": [],
        "attributes": {"pkce.code.challenge.method": "S256"},
    }

    existing = find_client(client, admin_url, realm, client_id)
    if existing is None:
        response = client.post(
            f"{admin_url}/realms/{realm}/clients", json=configuration
        )
        response.raise_for_status()
        existing = find_client(client, admin_url, realm, client_id)
        if existing is None:
            raise RuntimeError(f"Keycloak did not create client {client_id}")
        return existing

    existing.update(configuration)
    response = client.put(
        f"{admin_url}/realms/{realm}/clients/{existing['id']}",
        json=existing,
    )
    response.raise_for_status()
    return existing


def ensure_scope(
    client: httpx.Client,
    admin_url: str,
    realm: str,
    name: str,
    client_uuid: str,
    client_id: str,
) -> None:
    response = client.get(
        f"{admin_url}/realms/{realm}/client-scopes",
        params={"search": name},
    )
    response.raise_for_status()
    matches = [scope for scope in response.json() if scope["name"] == name]

    if matches:
        scope = matches[0]
    else:
        response = client.post(
            f"{admin_url}/realms/{realm}/client-scopes",
            json={
                "name": name,
                "protocol": "openid-connect",
                "attributes": {
                    "display.on.consent.screen": "false",
                    "include.in.token.scope": "true",
                },
            },
        )
        response.raise_for_status()
        response = client.get(
            f"{admin_url}/realms/{realm}/client-scopes",
            params={"search": name},
        )
        response.raise_for_status()
        matches = [scope for scope in response.json() if scope["name"] == name]
        if not matches:
            raise RuntimeError(f"Keycloak did not create scope {name}")
        scope = matches[0]

    response = client.get(
        f"{admin_url}/realms/{realm}/client-scopes/{scope['id']}/protocol-mappers/models"
    )
    response.raise_for_status()
    if not any(mapper["name"] == "mcp-server-audience" for mapper in response.json()):
        response = client.post(
            f"{admin_url}/realms/{realm}/client-scopes/{scope['id']}/protocol-mappers/models",
            json={
                "name": "mcp-server-audience",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-audience-mapper",
                "config": {
                    "included.client.audience": client_id,
                    "id.token.claim": "false",
                    "access.token.claim": "true",
                },
            },
        )
        response.raise_for_status()

    response = client.get(
        f"{admin_url}/realms/{realm}/clients/{client_uuid}/optional-client-scopes"
    )
    response.raise_for_status()
    if not any(entry["id"] == scope["id"] for entry in response.json()):
        response = client.put(
            f"{admin_url}/realms/{realm}/clients/{client_uuid}/optional-client-scopes/{scope['id']}"
        )
        response.raise_for_status()


def ensure_test_user(
    client: httpx.Client,
    admin_url: str,
    realm: str,
    username: str,
    password: str,
    email: str,
) -> None:
    user = find_user(client, admin_url, realm, username)
    if user is None:
        response = client.post(
            f"{admin_url}/realms/{realm}/users",
            json={
                "username": username,
                "email": email,
                "enabled": True,
                "emailVerified": True,
            },
        )
        response.raise_for_status()
        user = find_user(client, admin_url, realm, username)
        if user is None:
            raise RuntimeError(f"Keycloak did not create user {username}")

    response = client.put(
        f"{admin_url}/realms/{realm}/users/{user['id']}/reset-password",
        json={"type": "password", "value": password, "temporary": False},
    )
    response.raise_for_status()


def main() -> None:
    internal_url = required("KEYCLOAK_INTERNAL_URL").rstrip("/")
    mcp_base_url = urlsplit(required("MCP_BASE_URL"))
    if (
        mcp_base_url.scheme not in {"http", "https"}
        or not mcp_base_url.netloc
        or mcp_base_url.path != "/mcp"
        or mcp_base_url.query
        or mcp_base_url.fragment
    ):
        raise ValueError("MCP_BASE_URL must be an absolute URL ending in /mcp")
    redirect_uri = urlunsplit(
        (mcp_base_url.scheme, mcp_base_url.netloc, "/auth/callback", "", "")
    )
    realm = required("KEYCLOAK_REALM")
    client_id = required("KEYCLOAK_CLIENT_ID")
    client_secret = required("KEYCLOAK_CLIENT_SECRET")

    with httpx.Client(timeout=10) as client:
        wait_for_keycloak(client, internal_url)
        admin_response = client.post(
            f"{internal_url}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": required("KEYCLOAK_ADMIN_USERNAME"),
                "password": required("KEYCLOAK_ADMIN_PASSWORD"),
            },
        )
        admin_response.raise_for_status()
        client.headers["Authorization"] = (
            f"Bearer {admin_response.json()['access_token']}"
        )
        admin_url = f"{internal_url}/admin"

        ensure_realm(client, admin_url, realm)
        client_representation = ensure_client(
            client,
            admin_url,
            realm,
            client_id,
            client_secret,
            redirect_uri,
        )
        ensure_scope(
            client,
            admin_url,
            realm,
            required("MCP_REQUIRED_SCOPE"),
            client_representation["id"],
            client_id,
        )

        if os.getenv("KEYCLOAK_TEST_USER_ENABLED", "true").lower() == "true":
            ensure_test_user(
                client,
                admin_url,
                realm,
                required("KEYCLOAK_TEST_USERNAME"),
                required("KEYCLOAK_TEST_PASSWORD"),
                required("KEYCLOAK_TEST_USER_EMAIL"),
            )

    print(f"Keycloak realm '{realm}' is configured.")


if __name__ == "__main__":
    main()
