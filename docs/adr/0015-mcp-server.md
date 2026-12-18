# ADR-0015: A governed MCP server: AI assistants work as the signed-in person

| Status | **Accepted** (live on the public demo since 2026-12-18) |
|---|---|
| Date | 2026-12-18 |
| Deciders | Platform Architect |
| Related | ADR-0003 (OPA), ADR-0004 (OpenMetadata), ADR-0012 (data access requests), ADR-0013 (Trino authentication; **amended** here), ADR-0014 (semantic layer) |

## Context

People increasingly work with general AI assistants (Claude, ChatGPT,
Copilot in VS Code, Cursor). These speak the **Model Context Protocol (MCP)**,
an open standard for connecting assistants to systems; remote MCP servers
authenticate users with OAuth 2.1. Customers will want their assistant to
answer questions about their data. The usual shortcuts are dangerous: a
shared "AI account" with broad read rights bypasses per-person access
policies, and copying data into the assistant's environment loses control.

The platform already has what a governed connection needs: Keycloak for
identity, OPA deciding per table and column in Trino (ADR-0003, ADR-0012),
the catalog (ADR-0004) and governed metric definitions (ADR-0014). The nao
agent (21-nao) is a chat UI inside the platform, not something external
assistants can use.

## Decision

Run a **remote MCP server** in the platform (`platform-overlays/k3d-odap/24-mcp`),
at `https://<portal host>/mcp`, Streamable HTTP, stateless.

1. **OAuth 2.1 resource server, Keycloak as authorization server.** The
   server publishes Protected Resource Metadata (RFC 9728) and answers 401
   with a `WWW-Authenticate` challenge naming it and scope `mcp`. Assistants
   register themselves (anonymous dynamic client registration, limited to
   known AI-client redirect hosts and 1,000 clients), must use PKCE S256, and
   the person sees a consent screen. Tokens are accepted only with the
   server's own audience (client scope `mcp` with an audience mapper),
   from realm `odap`, and never for service accounts.
2. **Data as the person, by impersonation.** The server signs in to Trino
   as its own password account `mcp-server` and sets the session user to the
   person (`X-Trino-User`). One OPA rule allows exactly this: `mcp-server`
   may impersonate people, never service accounts or technical accounts.
   Every later decision (roles, data-product grants, purpose binding, column
   masks) is then made for the person. The token itself is never passed on.
   **This amends ADR-0013**, which forbade all impersonation: the exception
   is this one account, whose password exists only in the server's Secret.
3. **Read-only by construction.** A SQL guard admits one statement per call,
   starting with SELECT, WITH, VALUES, TABLE, SHOW, DESCRIBE or EXPLAIN, with
   no write or admin keyword anywhere (comments and literals stripped
   first). OPA remains the authority; the guard is defence in depth and gives
   clear errors. Row limits, a 60-second limit (the server cancels the query
   in Trino) and fair-use limits per person and per AI client.
4. **Semantic layer first.** The server loads the Ossie semantic model and
   compiles metric queries itself, with the snapshot semantics the model
   describes: quarterly counts are never summed over quarters (latest quarter
   by default, last quarter per year at year grain), and mixing additive and
   snapshot metrics in one result is refused unless per quarter. Its
   instructions tell assistants to prefer governed metrics over free SQL.
5. **Catalog through a read-only bot.** OpenMetadata is read as bot
   `mcpcatalogbot` with a role that allows viewing metadata and denies every
   other operation, including the views that expose data (sample rows,
   failed-row samples, profiles, query logs): data is only ever read in
   Trino, as the person. Concept locations come from the Ossie mapping file,
   because OpenMetadata 2.1.2 requires edit rights to list ontology concepts.
6. **Accountability.** Every call writes an audit line (person, AI client,
   tool, outcome, Trino query id, arguments) and a Langfuse trace, without
   data rows. Trino sees source `platform-mcp` and client tags per assistant.

## Consequences

- People can use the assistant they already have, with no new account and no
  copy of the data. Governance is identical for people and their assistants:
  the same question gives different answers to people with different access,
  and a denial points to the access-request flow (ADR-0012).
- Query results do leave the platform, to the AI service the person chose,
  like copying them into a chat. The demo exposes open data only. For
  confidential data, organisations should pair the server with an assistant
  they control (local or European models); the server cannot tell.
- One more component with a privileged capability: `mcp-server` can act for
  any person. Mitigations: the password exists only in the server's Secret,
  the OPA rule excludes service accounts, the server only names the person
  from a verified token with its own audience, and every query is attributable.
- Operations: registered AI clients accumulate in Keycloak (cleanup), the
  Trino password and the bot token need rotation, and the edge carries two
  extra rate limits. Third-party client menus change, so the setup page needs
  occasional checks.
- Keycloak 25 ignores RFC 8707 `resource`; the audience depends on the client
  asking for scope `mcp` (named in the metadata and the challenge).

## Alternatives considered

| Alternative | Why not (now) |
|---|---|
| Pass the person's token to Trino | Forbidden by the MCP specification (token passthrough): the token's audience would have to include Trino, so any MCP token would also be a Trino token. |
| Keycloak token exchange (RFC 8693) to a Trino token per person | Clean, and no impersonation right needed. Standard token exchange is only GA from Keycloak 26.2; revisit after the upgrade. |
| One shared AI service account | Bypasses per-person policies, grants and masks; exactly what this design avoids. |
| OpenMetadata's own MCP server | Catalog only, no governed SQL and no semantic layer; acts under OpenMetadata permissions. A possible complement for catalog curation. |
| Expose nao over MCP | nao is an agent with its own model and a shared Trino account (`nao-agent`); the external assistant would be a second agent on top, and access would not be per person. |
| Ontop SPARQL endpoint for assistants | One database account for all callers (ADR-0014): bypasses OPA. |

## Verification (2026-12-18, live)

- OAuth like an assistant (`24-mcp/e2e/oauth_token.py`, through the public
  edge): registration, PKCE S256 enforced (no PKCE and `plain` refused),
  consent screen, token with the MCP audience; client deleted afterwards.
- `24-mcp/e2e/smoke.py` as `demo`: 16/16 checks pass (all eleven tools, the
  expected refusals for DROP, two statements and an additive+snapshot mix).
- A temporary person without grants: "access denied" on the DFU marts and
  0/6 queryable tables, with the access-request link; user deleted after.
- OPA rule tests 3/3; server unit tests 58/58; Trino TLS verified against
  the platform CA; audit lines and Langfuse traces present.
