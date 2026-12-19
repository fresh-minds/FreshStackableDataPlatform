# ADR-0013: Trino authenticates every caller

| Status | **Accepted**; amended by ADR-0015 (one impersonation exception) |
|---|---|
| Date | 2026-12-17 |
| Deciders | Platform Architect |
| Related | ADR-0003 (OPA), ADR-0012 (data access requests) |

## Context

Until 2026-12-17 Trino ran with `authentication: []`. Every client named its
own user in the `X-Trino-User` header and OPA believed it. Two earlier
attempts had been rolled back: the `trino-static-uwv` password sidecar
crash-looped, and the Stackable OIDC AuthenticationClass rejected every
Keycloak token because it builds the expected issuer from the internal
Keycloak URL while Keycloak always issues tokens with its public hostname.

That made the OPA policy advisory. Code in a Jupyter notebook could claim
`smoketest` and write to every layer, and the grants from ADR-0012 meant
nothing against a client that claimed another user's name. Superset, dbt,
OpenMetadata and nao all queried as `smoketest` or `nao-agent` without a
password.

## Decision

Trino requires authentication, with two authenticators
(`http-server.authentication.type=PASSWORD,JWT`):

- **Services use passwords.** Stackable's `trino-static-uwv` AuthenticationClass,
  with one account per client, so each can be revoked on its own:

  | Account | Used by | OPA role |
  |---|---|---|
  | `smoketest` | smoke tests, Airflow/dbt pipelines | `smoketest` (writes bronze/silver/gold) |
  | `superset` | the three Superset connections | `platform_reader` (read-only, PII masked) |
  | `openmetadata` | OpenMetadata catalog ingestion | `platform_reader` |
  | `nao-agent` | nao analytics agent | `nao_agent` (read-only) |

- **People use Keycloak tokens.** Trino's JWT authenticator reads the realm's
  signing keys from the internal JWKS URL, takes the user from
  `preferred_username` and accepts only tokens with audience `trino`. The
  Keycloak client `jupyter` adds that audience (mapper `trino-audience`) and
  issues 8-hour access tokens (the SSO session maximum), and JupyterHub
  injects the token into each notebook pod (`KEYCLOAK_ACCESS_TOKEN`), where
  `uwv_lab.trino` uses it. The issuer is deliberately not pinned: it is the
  public hostname, which differs per deployment, and the realm's own keys
  already prove where a token comes from.
- **Nobody may impersonate.** `ImpersonateUser` is no longer an allowed
  meta-operation in `trino-base.rego`: once callers are authenticated, a
  password account sending another user's name in `X-Trino-User` is denied.
  *Amended by ADR-0015 (2026-12-18):* the MCP server's account `mcp-server`
  may act for people, never for service accounts
  (`platform-overlays/k3d-odap/24-mcp/opa/trino-mcp-impersonation.rego`).

## Consequences

- OPA's decisions are now about a proven identity. A notebook user queries
  as themselves and gets exactly their grants; claiming another name fails
  with "Access Denied: User … cannot impersonate".
- Superset loses the write access it had as `smoketest`. Dashboards still
  read as one service identity: everyone who may see a dashboard sees the
  same data. Per-user Superset access (impersonation with an explicit OPA
  rule for `superset`) is a separate decision.
- People have no realm roles in Trino yet: JWT carries no groups and Trino
  has no group provider, so a notebook user sees only what their access
  grants allow. Mapping Keycloak roles (for example via the nightly user
  sync writing a ConfigMap for OPA) is the follow-up.
- A notebook keeps working for the length of the login session (8 hours);
  after that the user restarts the server from the Hub for a fresh token.
- Passwords: the repo's values are public dev defaults. A cluster others can
  reach must use its own random values (the live cluster does); after a
  change, Trino's `password-file-updater` sidecar reloads them.
- Every client changes at once: with authentication on, Trino returns 401
  for a request without credentials, and before that it returned 401 for a
  request with them. The switch is one coordinated change.

## Alternatives

- **Stackable OIDC AuthenticationClass.** Rejected for now: it derives the
  issuer from its own hostname/port settings, which cannot match Keycloak's
  public issuer from inside the cluster without rewriting DNS.
- **Per-user passwords for notebooks.** Rejected: a second credential per
  person, kept in sync with Keycloak.
- **A shared `jupyter` service account with impersonation.** Rejected: the
  password would sit in every notebook pod, so any user could impersonate
  any other.
