import base64
import hashlib
import json
import logging
import os
import secrets
import tempfile
import threading
import unittest
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

from starlette.testclient import TestClient


class OAuthProtectedMCPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data_dir = tempfile.TemporaryDirectory()
        cls.environment = patch.dict(
            os.environ,
            {
                "MCP_BASE_URL": "http://localhost:8000/mcp",
                "KEYCLOAK_BASE_URL": "http://auth.test",
                "KEYCLOAK_REALM": "demo-mcp",
                "KEYCLOAK_CLIENT_ID": "mcp-server",
                "KEYCLOAK_CLIENT_SECRET": "test-client-secret",
                "JWT_SIGNING_KEY": "test-signing-key-that-is-long-enough",
                "FASTMCP_HOME": cls.data_dir.name,
            },
        )
        cls.environment.start()

        from fastmcp.server.auth.oidc_proxy import OIDCProxy
        from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair

        cls.key_pair = RSAKeyPair.generate()
        cls.issuer = "http://auth.test/realms/demo-mcp"
        token = cls.key_pair.create_token(
            issuer=cls.issuer,
            audience="mcp-server",
            scopes=["mcp:access"],
        )

        class TokenHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                request_data = parse_qs(body.decode())
                grant_type = request_data.get("grant_type", [""])[0]
                if grant_type not in {"authorization_code", "refresh_token"}:
                    self.send_error(400)
                    return
                token_response = {
                    "access_token": token,
                    "refresh_token": "upstream-refresh-token",
                    "token_type": "Bearer",
                    "expires_in": 300,
                    "refresh_expires_in": 3600,
                    "scope": "mcp:access",
                }
                response_body = json.dumps(token_response).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response_body)))
                self.end_headers()
                self.wfile.write(response_body)

            def log_message(self, format_string: str, *args: object) -> None:
                logging.getLogger("test_oidc_provider").debug(format_string, *args)

        cls.token_server = ThreadingHTTPServer(("127.0.0.1", 0), TokenHandler)
        cls.token_server_thread = threading.Thread(
            target=cls.token_server.serve_forever, daemon=True
        )
        cls.token_server_thread.start()
        upstream_base_url = f"http://127.0.0.1:{cls.token_server.server_port}"
        cls.verifier = JWTVerifier(
            public_key=cls.key_pair.public_key,
            issuer=cls.issuer,
            audience="mcp-server",
            required_scopes=["mcp:access"],
        )
        oidc_configuration = SimpleNamespace(
            authorization_endpoint=f"{upstream_base_url}/authorize",
            token_endpoint=f"{upstream_base_url}/token",
            issuer=cls.issuer,
            jwks_uri="http://auth.test/certs",
            revocation_endpoint=None,
            service_documentation=None,
        )
        cls.oidc_patch = patch.object(
            OIDCProxy, "get_oidc_configuration", return_value=oidc_configuration
        )
        cls.verifier_patch = patch(
            "fastmcp.server.auth.providers.jwt.JWTVerifier",
            return_value=cls.verifier,
        )

        async def verify_upstream_token(_, token: str):
            return await cls.verifier.verify_token(token)

        cls.access_patch = patch.object(
            OIDCProxy, "load_access_token", new=verify_upstream_token
        )
        cls.oidc_patch.start()
        cls.verifier_patch.start()
        cls.access_patch.start()

        import main
        import auth as project_auth

        cls.application = main.app
        cls.mcp_app = main.mcp_app
        project_auth.auth._require_authorization_consent = False
        cls.client = TestClient(cls.application, base_url="http://localhost:8000")
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        cls.access_patch.stop()
        cls.verifier_patch.stop()
        cls.oidc_patch.stop()
        cls.environment.stop()
        cls.token_server.shutdown()
        cls.token_server.server_close()
        cls.token_server_thread.join(timeout=5)
        cls.data_dir.cleanup()

    def setUp(self) -> None:
        self.valid_token = self.key_pair.create_token(
            issuer=self.issuer,
            audience="mcp-server",
            scopes=["mcp:access"],
        )

    def bearer_headers(self, token: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json, text/event-stream"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _rpc_result(self, response) -> dict:
        self.assertEqual(response.status_code, 200, response.text)
        for line in response.text.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
        return response.json()

    def _post_rpc(
        self,
        method: str,
        request_id: int,
        token: str,
        session_id: str | None = None,
        params: dict | None = None,
    ):
        headers = self.bearer_headers(token)
        headers["Content-Type"] = "application/json"
        if session_id:
            headers["Mcp-Session-Id"] = session_id
            headers["Mcp-Protocol-Version"] = "2025-03-26"
        return self.client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params or {},
            },
        )

    def test_unauthenticated_mcp_request_is_rejected(self) -> None:
        response = self.client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        self.assertEqual(response.status_code, 401)

    def test_existing_fastapi_routes_remain_available(self) -> None:
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertEqual(root.json()["mcp_endpoint"], "/mcp")
        self.assertEqual(self.client.get("/health").json(), {"status": "healthy"})

    def test_discovery_and_dynamic_client_registration(self) -> None:
        authorization_metadata = self.client.get(
            "/.well-known/oauth-authorization-server"
        )
        self.assertEqual(authorization_metadata.status_code, 200)
        metadata = authorization_metadata.json()
        self.assertEqual(
            metadata["authorization_endpoint"], "http://localhost:8000/authorize"
        )
        self.assertEqual(metadata["token_endpoint"], "http://localhost:8000/token")

        resource_metadata = self.client.get(
            "/.well-known/oauth-protected-resource/mcp"
        )
        self.assertEqual(resource_metadata.status_code, 200)
        self.assertEqual(
            resource_metadata.json()["resource"], "http://localhost:8000/mcp"
        )

        registration = self.client.post(
            "/register",
            json={
                "client_name": "offline-test-client",
                "redirect_uris": ["http://localhost:8765/callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
                "scope": "mcp:access",
            },
        )
        self.assertEqual(registration.status_code, 201, registration.text)
        self.assertIn("client_id", registration.json())

        route_paths = {route.path for route in self.mcp_app.routes}
        self.assertIn("/authorize", route_paths)
        self.assertIn("/auth/callback", route_paths)
        self.assertIn("/token", route_paths)

    def test_authorization_callback_and_refresh_flow(self) -> None:
        redirect_uri = "http://localhost:8765/callback"
        registration = self.client.post(
            "/register",
            json={
                "client_name": "oauth-flow-test",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
                "scope": "mcp:access",
            },
        )
        self.assertEqual(registration.status_code, 201, registration.text)
        client_id = registration.json()["client_id"]

        code_verifier = secrets.token_urlsafe(32)
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(code_verifier.encode()).digest()
        ).decode().rstrip("=")
        authorization = self.client.get(
            "/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "scope": "mcp:access",
                "state": "client-state",
            },
            follow_redirects=False,
        )
        self.assertEqual(authorization.status_code, 302, authorization.text)
        upstream_url = urlparse(authorization.headers["location"])
        self.assertEqual(upstream_url.path, "/authorize")
        upstream_params = parse_qs(upstream_url.query)
        self.assertEqual(
            upstream_params["redirect_uri"][0],
            "http://localhost:8000/auth/callback",
        )
        self.assertEqual(upstream_params["code_challenge_method"][0], "S256")

        callback = self.client.get(
            "/auth/callback",
            params={"code": "upstream-code", "state": upstream_params["state"][0]},
            follow_redirects=False,
        )
        self.assertEqual(callback.status_code, 302, callback.text)
        client_callback = urlparse(callback.headers["location"])
        self.assertEqual(client_callback.path, "/callback")
        callback_params = parse_qs(client_callback.query)
        self.assertEqual(callback_params["state"], ["client-state"])

        exchange = self.client.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": callback_params["code"][0],
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": code_verifier,
            },
        )
        self.assertEqual(exchange.status_code, 200, exchange.text)
        tokens = exchange.json()
        self.assertTrue(tokens["access_token"])
        self.assertTrue(tokens["refresh_token"])

        refresh = self.client.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": client_id,
            },
        )
        self.assertEqual(refresh.status_code, 200, refresh.text)
        self.assertTrue(refresh.json()["access_token"])

    def test_signed_tokens_are_checked_for_claims_and_expiry(self) -> None:
        invalid_tokens = [
            type(self.key_pair).generate().create_token(
                issuer=self.issuer,
                audience="mcp-server",
                scopes=["mcp:access"],
            ),
            self.key_pair.create_token(
                issuer=self.issuer,
                audience="another-service",
                scopes=["mcp:access"],
            ),
            self.key_pair.create_token(
                issuer="http://untrusted.test",
                audience="mcp-server",
                scopes=["mcp:access"],
            ),
            self.key_pair.create_token(
                issuer=self.issuer,
                audience="mcp-server",
                scopes=["other:scope"],
            ),
            self.key_pair.create_token(
                issuer=self.issuer,
                audience="mcp-server",
                scopes=["mcp:access"],
                expires_in_seconds=-1,
            ),
        ]
        for token in invalid_tokens:
            with self.subTest(token=token[-12:]):
                response = self.client.post(
                    "/mcp",
                    headers=self.bearer_headers(token),
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/list",
                        "params": {},
                    },
                )
                self.assertEqual(response.status_code, 401)

    def test_all_six_tools_are_discoverable_and_executable_with_auth(self) -> None:
        products_fetch = AsyncMock(return_value={"source": "products"})
        posts_fetch = AsyncMock(return_value={"source": "posts"})
        with (
            patch("tools.products.fetch_data", products_fetch),
            patch("tools.posts.fetch_data", posts_fetch),
        ):
            initialize = self._post_rpc(
                "initialize",
                1,
                self.valid_token,
                params={
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "offline-test", "version": "1"},
                },
            )
            initialized = self._rpc_result(initialize)
            self.assertIn("protocolVersion", initialized["result"])
            session_id = initialize.headers["mcp-session-id"]

            notification_headers = self.bearer_headers(self.valid_token)
            notification_headers.update(
                {
                    "Content-Type": "application/json",
                    "Mcp-Session-Id": session_id,
                    "Mcp-Protocol-Version": "2025-03-26",
                }
            )
            self.client.post(
                "/mcp",
                headers=notification_headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )

            listing = self._post_rpc(
                "tools/list", 2, self.valid_token, session_id=session_id
            )
            tools = self._rpc_result(listing)["result"]["tools"]
            names = {tool["name"] for tool in tools}
            expected_calls = {
                "get_products": {"limit": 1},
                "get_product_details": {"product_id": 1},
                "search_products": {"query": "phone"},
                "get_posts": {"limit": 1},
                "get_post_details": {"post_id": 1},
                "search_posts": {"query": "technology"},
            }
            self.assertEqual(names, set(expected_calls))

            for request_id, (name, arguments) in enumerate(
                expected_calls.items(), start=3
            ):
                response = self._post_rpc(
                    "tools/call",
                    request_id,
                    self.valid_token,
                    session_id=session_id,
                    params={"name": name, "arguments": arguments},
                )
                result = self._rpc_result(response)["result"]
                self.assertFalse(result.get("isError", False), name)

            self.assertEqual(products_fetch.await_count, 3)
            self.assertEqual(posts_fetch.await_count, 3)


if __name__ == "__main__":
    unittest.main()
