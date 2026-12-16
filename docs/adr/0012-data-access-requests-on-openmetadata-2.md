# ADR-0012: Data access requests on OpenMetadata 2.x tasks

| Status | **Accepted** |
|---|---|
| Date | 2026-12-16 |
| Deciders | Platform Architect, Data Office |
| Supersedes | The request mechanism of [ADR-0008](0008-self-service-data-access.md) (the "Request Access" text convention and the webhook-driven bridge) |
| Related | ADR-0003 (OPA), ADR-0004 (OpenMetadata) |

## Context

ADR-0008 built self-service access on OpenMetadata 1.x: a requester filed a
generic task whose description contained "Request Access", and
om-access-bridge granted a Keycloak role when a webhook reported the task
resolved. That had four weaknesses:

1. The request was free text; the bridge had to parse it.
2. The webhook body was trusted, and `/replay` was reachable from outside.
3. The grant never reached Trino: Trino runs without authentication and has
   no group provider, so OPA sees an empty `groups` list and the new realm
   role was never consulted.
4. A grant never ended.

OpenMetadata 2.0 introduced tasks as entities, with a dedicated
**DataAccessRequest** task type (payload: access type, requested access,
reason, expiration date) and the lifecycle Open → Approved → Granted →
Revoked / Expired, driven by a governance workflow. The open-source edition
ships the task type and the API, but **not** the "Request access" button
(its UI hooks return null outside Collate), not the
`DataAccessRequestTaskWorkflow` and not the Policy Agent that carries out
grants. The Policy Agent has no Trino support in any edition.

## Decision

Upgrade OpenMetadata to **2.1.2** (the latest open-source release) and build
the missing halves in om-access-bridge
([platform/18-om-access-bridge](../../platform/18-om-access-bridge/README.md)):

- **Request.** The bridge serves a request page at `/access-request-api/` on
  the portal host, behind the portal's oauth2-proxy. The ingress forwards the
  user's Keycloak access token; the bridge verifies signature, issuer and
  client (`azp=portal`), so the requester is never a free-text field. It files
  the DataAccessRequest task *as that user* (bot impersonation), with the
  bridge bot as reviewer.
- **Approval.** The bridge installs its own `DataAccessRequestTaskWorkflow`.
  OpenMetadata assigns the task to the asset's owners (team owners are
  expanded to their members; no owners → admins, never auto-approval).
  Owners approve or reject in the OpenMetadata UI. OpenMetadata refuses
  self-approval (TaskAuthorPolicy denies ResolveTask to the task's filer), and
  the bridge refuses again any approval by the requester or a bot.
- **Enforcement.** A reconcile loop (every 20 s, and at once on the webhook,
  whose body is ignored) reads the tasks through the API:
  Approved → Keycloak realm role + OPA grant → `markAsGranted`;
  Granted past its expiration date → `expire`;
  ManualRevoke → remove → `markAsRevoked` / `markAsExpired`.
  Keycloak roles the bridge created (`managedBy=om-access-bridge`) are
  reconciled declaratively.
- **Trino.** Because Trino carries no groups, OPA looks grants up by Trino
  username in ConfigMap `opa-access-grants`, which the bridge writes
  (`opa-policies-src/trino/trino-access-grants.rego`). A data-product grant
  covers exactly the product's Trino tables at that moment, plus listing them.

Roles: `data_product:<product FQN>` for a data product, and
`data_access:<catalog>.<schema>` for a single Trino table (schema-scoped, as
in ADR-0008).

## Consequences

- The access-request lifecycle, including approver, reason, expiry and
  resolution comments, is recorded in OpenMetadata.
- Access follows the product: adding a table to a data product grants it to
  everyone holding the product, removing it revokes it.
- **Trino identity is still self-declared.** Without Trino authentication
  any client can claim any user name, so this enforces correctly only for
  clients that pass the real user (Superset with impersonation, JupyterHub).
  Trino authentication (OAuth2/JWT) is the follow-up that makes the grants
  meaningful against a hostile client.
- OpenMetadata 2.1 needs OpenSearch ≥ 3.4. It gets its own release
  `opensearch-om` (OpenSearch 3.x); the logging OpenSearch stays on 2.x.
- The bridge uses its own bot, `accessbridgebot`, with impersonation and a
  least-privilege role (`setup-bot.py`): it may read data products, tables
  and tasks, install its workflow and resolve tasks it reviews. Creating the
  bot needs an OpenMetadata admin once.
- OPA applies a change a few seconds after OpenMetadata shows it (bundle
  polling).

## Alternatives considered

- **Collate** (the commercial edition) has the button and the Policy Agent,
  but no Trino support and a licence.
- **Stay on 1.12 and keep the text convention**: no lifecycle, no expiry, and
  the grant still would not reach Trino.
- **Write grants into Trino itself** (system access control file or Ranger):
  a second policy engine next to OPA.
