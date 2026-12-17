# om-access-bridge: data access requests (ADR-0012)

Turns approved OpenMetadata 2.x **Data Access Requests** into access in
Trino. Open-source OpenMetadata has the task type and its lifecycle, but not
the "Request access" button, the approval workflow or anything that carries
out a grant. This service supplies all three.

```
portal user ──► /access-request-api/  (behind the portal oauth2-proxy)
                    │  files the task as that user (bot impersonation)
                    ▼
OpenMetadata ── DataAccessRequestTaskWorkflow ──► owners approve / reject in the UI
                    │  webhook (wake-up only) + poll every 20 s
                    ▼
om-access-bridge ──► Keycloak realm role   data_product:<fqn> | data_access:<catalog>.<schema>
                 └─► ConfigMap opa-access-grants ──► OPA bundle ──► Trino
```

| Status in OpenMetadata | What the bridge does | Next status |
|---|---|---|
| Open | nothing: waiting for an owner | Approved / Rejected (owner) |
| Approved | checks the approver is not the requester or a bot; grants the role; publishes the OPA grants; resolves `markAsGranted` | Granted |
| Granted | keeps the grant; when `expirationDate` passes it resolves `expire` | ManualRevoke |
| ManualRevoke | removes the role (unless another granted request still needs it) and the OPA grant; resolves `markAsRevoked` / `markAsExpired` | Revoked / Expired |

Owners revoke a grant in OpenMetadata with the `revoke` transition.

## Files

| Path | What |
|---|---|
| `app/app.py` | The service: request API and page, reconcile loop, webhook |
| `app/static/index.html` | Request page (data products, request dialog, my requests) |
| `app/workflows/DataAccessRequestTaskWorkflow.json` | Governance workflow, installed at startup (`PUT /governance/workflowDefinitions`) |
| `app/test_app.py` | Unit tests of the planning logic, the webhook signature and the workflow |
| `opa-access-grants.yaml` | ConfigMap OPA reads (`data.configmap["opa-access-grants"]["uwv-platform"]`); the bridge owns its `data.json` |
| `rbac.yaml` | ServiceAccount + Role: get/patch on that one ConfigMap |
| `ingress.yaml` | Only `/access-request-api/` and `/access-request-api/api/*`, with portal session (`auth-url`) |

The portal embeds the page at `/access-request/` (homepage tile *Data
access*, and **+ New → Request access**). The page sends `frame-ancestors
'self'`, so only the portal's own host may frame it; an expired session
sends the whole tab to sign-in, because Keycloak cannot be framed. The stock
portal image still has the v1 form at `/access-request/`; the live portal
image is patched to embed this page instead (FreshStackableDataPlatform,
`platform-overlays/k3d-odap/portal-patch/`).

The Trino side is `opa-policies-src/trino/trino-access-grants.rego`.

## API

All `/api/*` calls need a portal session; nginx passes the user's Keycloak
access token in `X-Auth-Request-Access-Token`, and the bridge verifies it
(signature, `KEYCLOAK_ISSUERS`, `azp` in `KEYCLOAK_ALLOWED_AZP`).

| Method + path | |
|---|---|
| `GET /api/me` | Signed-in user, OpenMetadata link, default and maximum access period |
| `GET /api/data-products` | Data products with owners and Trino tables |
| `GET /api/requests` | The user's own requests |
| `POST /api/requests` | `{"data_product": "<fqn>" \| "table": "trino.<cat>.<schema>.<table>", "purpose", "reason", "days"}` |
| `POST /webhooks/om` | Cluster-internal only. Verifies `X-OM-Signature` and triggers a reconcile; the body is ignored |
| `GET /health` | Status and the last reconcile round |

OpenMetadata allows one active request per requester and asset (HTTP 400
otherwise). A user who never signed in to OpenMetadata and is not yet synced
by `keycloak-om-user-sync` gets a 409 asking them to sign in once.

## Deploy

```bash
./build-and-load.sh          # docker build + k3d image import
kubectl apply -k .
bash ../../scripts/setup-om-bridge-subscription.sh   # webhook subscription, once
```

Secret `om-access-bridge-secret` (see `secret.yaml`, created out-of-band):

| Key | |
|---|---|
| `OM_BOT_TOKEN` | JWT of the `accessbridgebot` OpenMetadata bot (below) |
| `OM_WEBHOOK_SECRET` | Shared secret of the event subscription |
| `KEYCLOAK_CLIENT_SECRET` | Client `om-access-bridge`: service account with `manage-users`, `view-users`, `manage-realm` (creates the roles) |

### The bot

The bridge files requests on behalf of users (`X-Impersonate-User`) and is a
reviewer on every task, so it may resolve the transitions it owns. It runs as
its own bot, `accessbridgebot`, with role `AccessBridgeBotRole`. That role
allows only what the bridge does:

| Rule | Operations | Resources |
|---|---|---|
| Impersonate | `Impersonate` | all (the request is then authorised as that user) |
| Read | `ViewAll` | dataProduct, domain, table, team, task, workflowDefinition |
| Workflow | `Create`, `EditAll` | workflowDefinition |
| Resolve | `ResolveTask` if `isTaskReviewer()` | task |

plus OpenMetadata's `DefaultBotPolicy`. `setup-bot.py` creates the policy,
the role, the bot and its token; it needs the token of an OpenMetadata
admin (a bot cannot create bots):

```bash
OM_URL=http://openmetadata.uwv-meta.svc.cluster.local:8585 OM_ADMIN_TOKEN=<admin JWT> \
  python3 setup-bot.py --token-file /tmp/accessbridgebot.jwt
kubectl -n uwv-platform patch secret om-access-bridge-secret --type merge \
  -p "{\"stringData\":{\"OM_BOT_TOKEN\":\"$(cat /tmp/accessbridgebot.jwt)\"}}"
kubectl -n uwv-platform rollout restart deploy/om-access-bridge
```

Run it where that URL resolves (inside the cluster, e.g. in the bridge pod
with `kubectl cp` + `kubectl exec`). An admin token is a personal access
token from an admin's OpenMetadata profile page, or the `Authorization`
header the UI sends after an admin signs in. `/health` shows which bot the bridge
runs as. OpenMetadata's built-in `McpApplicationBot` also has impersonation
and works as a stopgap, but it may edit and delete everything.

### Who approves

The workflow assigns the data product's owners; a team owner is expanded to
its members. Make sure the owning team has members. With no owners at all,
OpenMetadata assigns the admins: never auto-approval. The requester cannot
approve their own request.

## Tests

```bash
cd app && python -m pytest -q test_app.py          # unit
bash tests/smoke/10-om-access-bridge.sh             # deployed and wired up
E2E_DATA_PRODUCT=<fqn> bash tests/integration/om-bridge-e2e.sh   # full cycle, ~1 min
```

## Limits

- Grants apply where people query as themselves: notebooks, which log into
  Trino with the user's Keycloak token (ADR-0013). Superset reads as one
  service account, so a grant does not change a dashboard.
- OPA applies a change a few seconds after OpenMetadata shows it (bundle
  polling).
- The request page covers data products; the API also accepts single Trino
  tables (schema-scoped role).
