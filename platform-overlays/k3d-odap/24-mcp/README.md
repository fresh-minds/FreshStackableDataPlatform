# Platform MCP server (`24-mcp/`)

A remote [Model Context Protocol](https://modelcontextprotocol.io) server that
lets AI assistants (Claude, ChatGPT, Copilot in VS Code, Cursor, Claude Code
and any other MCP client with OAuth) work with the platform **as the
signed-in person**: the catalog, the semantic layer and the data, read-only,
under the same access policies as everyone else. Decision and alternatives:
[ADR-0015](../../../docs/adr/0015-mcp-server.md). Public page:
<https://eu-sovereigndataplatform.com/ai/>.

```
Endpoint   https://platform.eu-sovereigndataplatform.com/mcp   (Streamable HTTP, stateless, JSON responses)
Metadata   https://platform.eu-sovereigndataplatform.com/.well-known/oauth-protected-resource/mcp
Sign-in    Keycloak realm odap: dynamic client registration, PKCE S256, consent screen, scope mcp
Demo       demo / demo (the shared public demo account)
```

## How a call is governed

```
AI assistant ──(1) OAuth: register, sign in, consent──▶ Keycloak (realm odap)
     │                                                  token: aud = …/mcp, scope mcp, preferred_username
     │(2) POST /mcp + Bearer token
     ▼
edge Caddy (rate limit per address) ─▶ ingress ─▶ platform-mcp pod
     │ checks signature (JWKS), issuer, audience = …/mcp, scope mcp, not a service account
     │ fair use per person (per AI client for demo), read-only SQL guard
     ├─(3) SQL as the person ─▶ Trino: account mcp-server + X-Trino-User=<person>
     │                          OPA: mcp-server may impersonate people only; then every table/column
     │                          check (roles, data-product grants, purpose, masks) is for the person
     ├─(4) catalog ─▶ OpenMetadata as bot mcpcatalogbot (view metadata only; no sample rows,
     │                profiles or query logs: data is only read in Trino, as the person)
     └─(5) audit line per call (stdout) + Langfuse trace mcp:<tool> (arguments and SQL, no data rows)
```

The token is never passed on: the server signs in to Trino with its own
account and names the person (impersonation, allowed by
`opa/trino-mcp-impersonation.rego` for this one account; ADR-0015 amends
ADR-0013 for it). A person without access gets "access denied" with a link to
the access-request page, exactly as in a notebook.

## What it offers

| Tool | What it does |
|---|---|
| `whoami` | Identity, visible catalogs, fair-use limits |
| `search_catalog` | Search tables, columns, glossary terms, dashboards, pipelines (OpenMetadata) |
| `describe_table` | Description, owners, domain, data product, tier, classifications, columns with glossary terms |
| `get_lineage` | Upstream/downstream lineage as a Mermaid diagram, with pipelines |
| `data_trust_report` | Owner, documentation, classification, tier, tests, lineage, glossary, data product, recency and *your* access |
| `list_metrics` | The governed metrics of the semantic layer (Apache Ossie), additive vs. snapshot |
| `query_metrics` | Metrics by dimensions, filters, period; compiled to SQL with the right snapshot semantics (latest quarter, or last quarter per year) |
| `get_dimension_values` | Distinct values of a dimension, for filters |
| `run_sql` | One read-only statement (SELECT/WITH/VALUES/TABLE/SHOW/DESCRIBE/EXPLAIN), row limit, time limit |
| `explore_ontology` | Business concepts, relationships in plain sentences, glossary terms, where each concept lives (tables and columns, from the Ossie mapping) |
| `list_data_products` | Data products with owners and tables, and which tables *you* may query |

Resources: `platform://guide`, `platform://semantic-model`,
`platform://ontology`. Prompts: `quarterly_briefing`, `explain_table`,
`platform_tour`. Every result has a readable text part (tables, Mermaid) and
`structuredContent`.

Limits (env, `server/platform_mcp/config.py`): 60 calls/min per person; for
`demo` 30/min per AI client and 180/min in total; 1,000 rows per result (200
for `demo`); queries stop after 60 s (the server cancels them in Trino).
Edge: 300 requests/min per address on `/mcp`, 30 client registrations per
10 minutes per address.

## Files

| Path | What |
|---|---|
| `server/` | The server (Python, MCP SDK 2.3, `uvicorn`), Dockerfile, unit tests (`server/tests`, 58 tests) |
| `deployment.yaml`, `ingress.yaml` | Deployment (non-root, read-only root FS, no service-account token), Service, public ingress for `/mcp` and the metadata path |
| `opa/` | The impersonation rule and its tests (`opa test opa/`) |
| `kustomization.yaml` | The above plus ConfigMap `opa-trino-mcp` (bundle label: the Stackable bundle builder picks it up) |
| `setup-secrets.sh` | Trino account `mcp-server` (in Secret `trino-static-users`) and Secret `platform-mcp` |
| `keycloak/setup-keycloak.sh` | Client scope `mcp`, anonymous registration policies, client policy `mcp-dynamic-clients` |
| `setup-om-bot.py` | The read-only OpenMetadata bot `mcpcatalogbot` |
| `build-and-load.sh` | Build the image and import it into k3d |
| `e2e/oauth_token.py`, `e2e/smoke.py` | End-to-end: sign in like an AI assistant (checks PKCE and audience), then call every tool |

The semantic model, ontology and Ossie mapping come from the DFU demo
(`demos/DFU_opensource_usage/deploy.sh`): ConfigMaps
`dfu-opensource-usage-semantic` (shared with nao) and
`dfu-opensource-usage-semantic-mapping` (MCP only, so nao's context stays the
same), projected into `/app/semantic`.

## Install or re-apply

All steps are idempotent.

```bash
cd platform-overlays/k3d-odap/24-mcp
./setup-secrets.sh                 # Trino account + Secret (the password-file-updater needs 1-2 min)
keycloak/setup-keycloak.sh         # scope, registration policies, client policy
TAG=odap/platform-mcp:$(date +%Y%m%d-%H%M) ./build-and-load.sh
# put that tag in deployment.yaml, then read the whole diff before applying:
kubectl diff -k . ; kubectl apply -k .
opa test opa/ && (cd server && python -m pytest -q tests)
```

Then the edge (relay VM, `/etc/caddy/Caddyfile.odap`; see
`website/edge/Caddyfile.excerpt`): the `@mcp` handle on the platform host,
and on the Keycloak host the two RFC 8414 rewrites and the `@dcr` rate limit.
Back up the file, validate with `/opt/caddy/caddy validate --adapter caddyfile
--config /etc/caddy/Caddyfile --envfile /etc/caddy/caddy.env`, reload.

### OpenMetadata bot

Bots cannot create bots, so `setup-om-bot.py` needs an admin token. The
procedure (done 2026-12-18 with a temporary user, and undone):

1. Create a temporary Keycloak user with an `@odap.local` e-mail, run the
   user sync (`kubectl -n odap-meta create job --from=cronjob/keycloak-om-user-sync <name>`).
2. Add the name to `adminPrincipals` in the database row
   `openmetadata_settings` / `authorizerConfiguration` (it overrides the
   Helm values) and restart OpenMetadata.
3. Sign in to OpenMetadata in a browser as that user and take the bearer
   token of a `/api/v1/users/loggedInUser` request.
4. `OM_URL=… OM_ADMIN_TOKEN_FILE=… python3 setup-om-bot.py --token-file bot.jwt`
   (it checks that the bot can view and do nothing else), then
   `OM_TOKEN_FILE=bot.jwt ./setup-secrets.sh` and
   `kubectl -n odap-platform rollout restart deploy/platform-mcp`.
5. Undo: hard-delete the temporary OpenMetadata user (while it is still
   admin), remove it from `adminPrincipals`, restart OpenMetadata, delete the
   Keycloak user and the sync job, delete the token files.

The bot's role `McpCatalogReaderRole` allows `ViewAll` and denies every other
operation, including the views that show data (sample rows, failed-row
samples, column profiles, query logs).

## Verify

```bash
python3 e2e/oauth_token.py /tmp/t.jwt            # as demo; --user=… --password-file=… for someone else
python3 e2e/smoke.py /tmp/t.jwt                   # --expect-denied for a person without grants
rm /tmp/t.jwt
curl -si -X POST https://platform.eu-sovereigndataplatform.com/mcp -d '{}' | grep -i www-authenticate
```

Last run 2026-12-18: all 16 smoke checks pass as `demo`; a person without
grants gets "access denied" on the DFU tables and 0/6 readable tables in
`list_data_products`; PKCE without S256 is refused; the token has the MCP
audience; audit lines and Langfuse traces (`mcp:<tool>`, tags `mcp`,
`tool:<tool>`) arrive.

## Operating notes

- **Audit:** `kubectl -n odap-platform logs deploy/platform-mcp | grep mcp_tool_call`
  (user, AI client, tool, outcome, duration, rows, Trino query id, arguments).
  In Trino, MCP queries have source `platform-mcp` and client tags `mcp`,
  `client:<id>`.
- **Registered clients** accumulate (one per AI assistant installation; the
  policy caps anonymous registrations at 1,000). They are clients with a UUID
  as client ID in realm `odap`; delete old ones with kcadm when needed.
- **Rotate** the Trino password by deleting key `mcp-server` from
  `trino-static-users` and re-running `setup-secrets.sh`; the bot token by
  re-running `setup-om-bot.py` (admin token needed) and `setup-secrets.sh`.
- **Keycloak specifics:** Keycloak 25 ignores the `resource` parameter
  (RFC 8707); the audience comes from the `mcp` scope's audience mapper, so a
  token only works here when the client asks for scope `mcp` (the server
  names it in its metadata and in the 401 challenge). Realm `odap` predates
  Keycloak's `basic` scope, so `sub` and `preferred_username` come from the
  scope's own mappers. A client that registers with only `openid` gets no
  scopes and cannot connect.
- **OpenMetadata 2.1.2** wants `EditAll` even to list ontology concepts, so
  the server reads concept locations from the Ossie mapping file, the same
  source the bindings in OpenMetadata come from.
