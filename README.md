# DummyJSON MCP with Keycloak

## Architecture

The existing FastMCP server and its six DummyJSON tools are mounted in the existing FastAPI application. FastMCP's documented `OIDCProxy` exposes OAuth discovery, dynamic client registration, authorization, callback, and token endpoints. It delegates user login to Keycloak, validates Keycloak access tokens against its discovered JWKS, and issues MCP access tokens. MCP requests require the configured `mcp:access` scope. OAuth registrations and upstream refresh tokens are encrypted on disk under `FASTMCP_HOME`.

PostgreSQL stores Keycloak realm, client, and user data. The database is on a private Compose network with a persistent volume and no published port.

## Local development

1. Copy `.env.example` to `.env`. Set strong, unique values for the database password, Keycloak admin password, client secret, OAuth test-user password, and signing key. Generate random values with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Start Keycloak and PostgreSQL, then bootstrap the realm and client:

   ```sh
   docker compose up -d postgres keycloak
   docker compose run --rm keycloak-bootstrap
   ```

3. Run the existing application from the project virtual environment:

   ```sh
   uvicorn main:app --host 127.0.0.1 --port 18000
   ```

   The test client runs OAuth authorization in a browser and uses the configured local test account:

   ```sh
   python test_client.py
   ```

The local callback URI is exactly `http://localhost:18000/auth/callback`. The bootstrap service configures that redirect in Keycloak. Keep `KEYCLOAK_BASE_URL=http://localhost:18080` for local development so discovery and JWKS URLs are reachable from the host-run app.

## Keycloak configuration

The bootstrap service idempotently creates realm `demo-mcp`, confidential OIDC client `mcp-server`, and the `mcp:access` client scope with an access-token audience mapper for `mcp-server`. The client allows only the configured exact callback URI, enables Authorization Code Flow, disables implicit and direct-grant flows, and requires PKCE S256. Set `KEYCLOAK_TEST_USER_ENABLED=true` locally to create/update the configurable development user; disable it for production.

To keep client IDs and the test user independent of Keycloak defaults, configure the same client ID, secret, realm, and scope in the application and bootstrap environment. Keycloak tokens are checked for signature, issuer, audience, expiry, and required scope. The proxy uses Keycloak refresh tokens when they are returned.

## Configuration

`.env.example` contains local settings and `.env.production.example` contains production placeholders. Required values include:

- Public MCP endpoint `MCP_BASE_URL` (must end in `/mcp`)
- Public Keycloak origin `KEYCLOAK_BASE_URL`, realm and client credentials
- PostgreSQL database, user, and password
- Keycloak bootstrap admin credentials and optional development-user credentials
- Stable, high-entropy `JWT_SIGNING_KEY` for FastMCP-issued tokens and encrypted OAuth state

Copy the production example to `.env` on the VPS and replace every blank secret. Do not commit `.env`. The signing key and `oauth_data` volume must remain stable/backed up to retain OAuth state and registrations.

## VPS deployment

1. Point `mcp.test.ghlprime.com` and `auth.test.ghlprime.com` DNS A/AAAA records to the VPS.
2. Copy `.env.production.example` to `.env`; provide strong secrets and keep the development user disabled.
3. Install Nginx and obtain TLS certificates for both domains, for example with Certbot. Configure the example at [`nginx/mcp.conf.example`](nginx/mcp.conf.example), replacing certificate paths as needed.
4. Start the stack:

   ```sh
   docker compose --profile production up -d --build
   ```

Only Nginx-facing application ports are bound to `127.0.0.1`; PostgreSQL is not published. Nginx forwards the original host and HTTPS headers to Keycloak and the MCP app. The MCP app enables Uvicorn proxy-header handling and is only exposed on loopback; keep it behind this trusted reverse proxy. Configure firewall rules to expose only ports 80/443.

The Compose bridge is assigned `172.30.0.0/24` with gateway `172.30.0.1`; Uvicorn and Keycloak trust forwarded headers only from that gateway. If the subnet is already in use on the VPS, change `DOCKER_SUBNET`, `DOCKER_GATEWAY`, and `UVICORN_FORWARDED_ALLOW_IPS` together to an unused private subnet/gateway before deployment.

The production MCP URL is `https://mcp.test.ghlprime.com/mcp`. The Keycloak public URL is `https://auth.test.ghlprime.com`. The exact Keycloak upstream redirect is `https://mcp.test.ghlprime.com/auth/callback`; the application mounts OAuth operations and discovery at the root and MCP at `/mcp`.

Keycloak/PostgreSQL data and FastMCP OAuth state use separate named volumes (`postgres_data`, `oauth_data`). Back up both before upgrades. PostgreSQL is reachable only by services on the private Compose network.

## Claude remote MCP connector

Add `https://mcp.test.ghlprime.com/mcp` as a remote MCP connector in Claude. FastMCP's OIDC proxy supports dynamic client registration for remote clients; Claude is redirected to Keycloak's default login, then back through the fixed callback. No FastMCP Gateway authentication or custom login UI is used. Ensure the public TLS certificate is valid and the two DNS records are reachable before connecting.

## Tests

Run the local offline auth and tool suite with:

```sh
python -m unittest discover -s tests -v
```

The OAuth-enabled end-to-end test client is `python test_client.py`; it lists and invokes all six tools after interactive sign-in. Validate the real Keycloak authorization/callback and restart persistence paths on the deployment stack with `docker compose logs keycloak keycloak-bootstrap app` and by restarting the services. Docker-based checks require Docker/Compose and reachable domain/TLS configuration.
