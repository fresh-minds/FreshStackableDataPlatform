# ODAP Live Cluster AI Stack (`nao` + `LiteLLM` + `Langfuse` + `Ollama` GPU)

Declarative Kubernetes manifests and portal patch for the live **`k3d-odap-platform`** cluster (`odap-platform` & `odap-auth` namespaces).

## Architecture

```
Browser / ODAP Portal (/embed/{nao,litellm,langfuse}/)
  ├── https://nao.eu-sovereigndataplatform.com       (or https://nao.odap.local:8443)
  │     ├─ public: `/`, `/login` → nao-sso-bridge (portal Keycloak session → nao session)
  │     └─ local:  nao-oauth2-proxy (Keycloak SSO, realm: odap)
  │          └─ nao (getnao/nao:0.4.11)
  │               ├─ Trino SQL (HTTPS :8443, user=nao-agent → read-only OPA role nao_agent)
  │               └─ OpenAI-compatible LLM calls ──► http://litellm:4000/v1
  │
  ├── https://litellm.eu-sovereigndataplatform.com   (or https://litellm.odap.local:8443)
  │     ├─ public: UI entry points → litellm-sso-bridge (portal Keycloak session → LiteLLM UI session)
  │     └─ local:  litellm-oauth2-proxy (Keycloak SSO on /ui; Bearer pass-through on /v1/*)
  │          └─ litellm (ghcr.io/berriai/litellm:v1.94.0)
  │               ├─ Inference ──► http://ollama:11434 ──► odap-ollama (NVIDIA GB10 CUDA 13.0)
  │               │                  Models: qwen3.5 (default), gemma4, qwen2.5-7b
  │               └─ Telemetry ──► http://langfuse:3000 (success_callback + failure_callback)
  │
  └── https://langfuse.eu-sovereigndataplatform.com  (or https://langfuse.odap.local:8443)
        └─ langfuse-web + langfuse-worker (langfuse:3.224.4)
             ├─ Native ODAP Keycloak OIDC SSO (/api/auth/callback/keycloak) + credentials login
             │    public /auth/sign-in auto-starts the Keycloak login (ingress-autologin.yaml)
             ├─ langfuse-postgres (Postgres 16)
             ├─ langfuse-clickhouse (ClickHouse 25.12)
             ├─ langfuse-redis (Redis 7)
             └─ MinIO S3 bucket `odap-langfuse` (https://minio.odap-platform.svc.cluster.local:9000)
```

## Layout

| Path | Description |
|---|---|
| `18-om-access-bridge/` | Live-only parts of the ODAP access-request bridge: public ingress behind the portal oauth2-proxy and the public token issuer / OpenMetadata URL. |
| `openmetadata/` | Live-only Helm values for OpenMetadata 2.1.2: public-domain auth URLs, the OpenSearch 3 host and DB pool sizes. Pass them on every `helm upgrade` of the live release. |
| `21-nao/` | `nao` analytics chat server (`getnao/nao:0.4.11`), dedicated Postgres, `oauth2-proxy`, ingresses, and seeded Trino + LiteLLM context (`context/nao_config.yaml`, `context/RULES.md`). |
| `22-litellm/` | LiteLLM proxy + Admin UI (`/ui`), dedicated Postgres, `Service/ollama` endpoint bridge to GPU `odap-ollama`, `oauth2-proxy`, and ingresses. |
| `23-langfuse/` | Full Langfuse v3 stack (`langfuse-web`, `langfuse-worker`, Postgres, ClickHouse, Redis, MinIO S3 event/media storage, native Keycloak OIDC). |
| `portal-patch/` | Non-destructive multi-stage Docker build on top of `odap/portal:public-20261020-no-recents` adding `/embed/{nao,litellm,langfuse}/`, sidebar **AI & Agents** section, `+ New → Ask nao`, and homepage tiles; removes the Trino tile (`/go/trino/` → Superset), the Multica/Nanitics pages, the six business personas (handbooks, Academy tracks, `/me` data) and Power BI (`/embed/powerbi/` → Superset); `/access-request/` embeds the data-product request page of om-access-bridge, with a homepage tile *Data access*; `/semantic-layer/` embeds the DFU semantic layer page (`/dfu-semantic/`, served by the DFU docs server), with a homepage tile *Semantic layer*; replaces the UWV branding with *EU Sovereign Data Platform* and drops the NiFi and Kafka tiles (not deployed). Live tag: `odap/portal:public-20261218-public-demo`. |
| `public-demo/` | One-click sign-in of the shared public demo account (see *Public demo* below). |
| `24-mcp/` | Platform MCP server at `/mcp`: AI assistants (Claude, ChatGPT, VS Code, Cursor) use the catalog, the semantic layer and the data as the signed-in person, read-only (ADR-0015; see *MCP server* below and `24-mcp/README.md`). |
| `coredns/pin-upstreams.sh` | Pins CoreDNS to fixed public resolvers (see below). |

## Re-apply Commands

```bash
kubectl apply -k platform-overlays/k3d-odap/23-langfuse/
kubectl apply -k platform-overlays/k3d-odap/22-litellm/
kubectl apply -f platform-overlays/k3d-odap/22-litellm/ollama-service.yaml
kubectl apply -k platform-overlays/k3d-odap/21-nao/
kubectl apply -k platform-overlays/k3d-odap/24-mcp/     # after its setup scripts, see 24-mcp/README.md
```

## nao single sign-on (`21-nao/sso-bridge*`)

nao OSS only has email/password login; its OIDC login needs an Enterprise
`NAO_LICENSE`. So people who are already signed in to the portal don't log in
again, `nao-sso-bridge` handles the entry pages (`/`, `/login`) on
`nao.eu-sovereigndataplatform.com`:

1. It checks the portal's `_portal` cookie (scoped to the parent domain)
   against the portal oauth2-proxy (`/oauth2/userinfo`). It trusts no
   forwarded identity headers.
2. It compares that identity with the browser's nao session.
3. If they differ, it signs the Keycloak user in with a password derived
   from `BRIDGE_SECRET`. On the first visit it creates the nao user in
   nao's Postgres, as a `user` member of the default org and project.

nao's public sign-up stays disabled, and `/api/auth/change-email` is blocked.
nao still enforces its own session on every other path.

```bash
kubectl -n odap-platform create secret generic nao-sso-bridge \
  --from-literal=bridge-secret="$(openssl rand -hex 32)"   # once
platform-overlays/k3d-odap/21-nao/sso-bridge/build-and-load.sh
kubectl apply -k platform-overlays/k3d-odap/21-nao/
kubectl apply -k platform-overlays/k3d-odap/24-mcp/     # after its setup scripts, see 24-mcp/README.md
```

## LiteLLM single sign-on (`22-litellm/sso-bridge*`)

This works like the nao bridge above. LiteLLM's own OIDC login is free for at
most 5 users, and the realm has more than that. `litellm-sso-bridge` handles
the UI entry points (`/ui`, `/ui/`, `/ui/login[/]`, `/sso/key/generate`,
`/fallback/login`) on `litellm.eu-sovereigndataplatform.com`:

- It checks the `_portal` cookie against the portal oauth2-proxy.
- It creates or updates a LiteLLM internal user through the admin API (master
  key). `user_id` and `user_email` are the Keycloak email. Every portal user
  becomes `proxy_admin` (`DEFAULT_USER_ROLE` in `sso-bridge.yaml`, a
  deliberate choice for a small trusted team, confirmed 2026-12-18); set it
  to `internal_user` to keep admin rights for Keycloak `platform_admin`
  (`ADMIN_ROLES`) only. The role is re-synced at each login.
- It logs in through `/v2/login` with a password derived from `BRIDGE_SECRET`
  and sets the UI's `token` cookie.

The `/v1/*` API and the rest of the UI go straight to LiteLLM, which checks
its own keys.

```bash
kubectl -n odap-platform create secret generic litellm-sso-bridge \
  --from-literal=bridge-secret="$(openssl rand -hex 32)"   # once
platform-overlays/k3d-odap/22-litellm/sso-bridge/build-and-load.sh
kubectl apply -k platform-overlays/k3d-odap/22-litellm/
```

## Langfuse single sign-on (`23-langfuse/ingress-autologin.yaml`)

Langfuse can't skip its sign-in page when there's only one SSO provider. On
the public host, ingress-nginx answers the exact path `/auth/sign-in` with a
small page. That page gets a NextAuth CSRF token and posts to
`/api/auth/signin/keycloak`, so portal users go straight through Keycloak.
`/auth/sign-in?password=1` shows Langfuse's own page, for the local `admin`
user. If a sign-in fails (`?error=`), the page stops and offers a retry link
instead of looping.

Every new Langfuse user becomes OWNER of the organisation `odap` and the
project `odap-ai` (`LANGFUSE_DEFAULT_ORG_ROLE` / `LANGFUSE_DEFAULT_PROJECT_ROLE`
in `23-langfuse/langfuse.yaml`), the same deliberate choice as for LiteLLM.
Self sign-up is not disabled, but the public host is only reachable after the
platform sign-in (the shared `demo` account is refused at the edge). LiteLLM
sends every call to this project (`success_callback`/`failure_callback`
`langfuse`, keys in secret `litellm`). Langfuse's Next.js server listens on
the pod address, so `kubectl port-forward` to it fails: test from inside the
cluster (for example from the LiteLLM pod).

## Portal image (`portal-patch/`)

```bash
docker build -t odap/portal:public-20261218-public-demo platform-overlays/k3d-odap/portal-patch
k3d image import odap/portal:public-20261218-public-demo -c odap-platform
kubectl -n odap-platform set image deploy/portal portal-web=odap/portal:public-20261218-public-demo
```

## Public demo (`public-demo/`, 2026-12-18)

The marketing site https://eu-sovereigndataplatform.com (source: `website/`)
has a button *Open de live demo* that signs visitors in as the shared
account `demo` / `demo` in one click:

1. The button links to `https://platform.eu-sovereigndataplatform.com/demo-login`.
   The edge Caddy sets the cookie `odap_demo=1` (2 minutes) and redirects to `/`.
2. The portal sends the browser to the Keycloak login page. There, the
   script from `public-demo/keycloak-demo-autologin.yaml` sees the cookie,
   deletes it and submits demo/demo. Without the cookie nothing happens.

Because everyone shares the account, the edge Caddy refuses `demo` (a 403
page with a contact link) for notebooks (`/jupyter`), CSV upload, writes to
the access-request API, OpenSearch Dashboards, the MinIO console, the Spark
UI, LiteLLM and Langfuse. The rules are in `website/edge/Caddyfile.excerpt`;
the live file is `/etc/caddy/Caddyfile.odap` on the relay VM. The user name
comes from the portal oauth2-proxy (`X-Auth-Request-Preferred-Username`), so a
client cannot override it.

Done by hand on the live cluster (not in code):

- Keycloak realm `odap`: user `demo` has password `demo` and only the realm
  role `platform_reader` (`default-roles-odap` removed, so no account console
  roles). Setting the password needs a temporary, weaker password policy.
- OpenMetadata: `demo` has the role ReadOnly; `ReadOnlyPolicy` also denies
  `CreateTask`, so demo cannot file tasks or requests.
- What demo gets: Superset Reader, Airflow Viewer, OpenMetadata read-only,
  Grafana viewer, nao, the semantic layer and dbt docs. nao chat history is
  shared by all demo visitors.

## MCP server (`24-mcp/`, 2026-12-18)

`https://platform.eu-sovereigndataplatform.com/mcp` lets AI assistants sign
in with Keycloak (dynamic client registration, PKCE, consent) and work as the
person: Trino queries run as them through the account `mcp-server`, which OPA
lets act for people only (ADR-0015 amends ADR-0013). Install, tests and
operations: `24-mcp/README.md`; public page: `/ai/` on the marketing site.

Done on the live cluster outside `kubectl apply -k 24-mcp/` (all scripted
and idempotent, except the OpenMetadata admin step):

- Secret `trino-static-users`: key `mcp-server`; Secret `platform-mcp`
  (`setup-secrets.sh`).
- Keycloak realm `odap`: client scope `mcp` (audience, `sub` and
  `preferred_username` mappers; realm default optional scope), anonymous
  client-registration policies (trusted AI-client hosts, max 1,000 clients,
  allowed scopes `mcp`, `offline_access`, `basic`, `openid`) and client
  policy `mcp-dynamic-clients` (PKCE S256, consent, no implicit or password
  grant) (`keycloak/setup-keycloak.sh`).
- OpenMetadata: bot `mcpcatalogbot` with role `McpCatalogReaderRole` and
  policy `McpCatalogReaderPolicy` (`setup-om-bot.py`, needs a temporary admin).
- ConfigMap `dfu-opensource-usage-semantic-mapping` (DFU `deploy.sh`).
- Edge Caddy: the `/mcp` route with its rate limit, the Keycloak well-known
  rewrites and the registration rate limit (`website/edge/Caddyfile.excerpt`).

## Pinned CoreDNS upstreams (`coredns/pin-upstreams.sh`)

CoreDNS took its upstream resolver from the node's `/etc/resolv.conf` when it
started. After this machine changed networks, that resolver was stale, every
external lookup failed and pip-installing pods (Airflow, dbt docs)
crash-looped. The script sets `forward . 9.9.9.9 149.112.112.112 1.1.1.1` and
writes `coredns.yaml.skip` in the k3s server's manifests directory, so a k3s
restart does not undo it. After a k3s upgrade, remove the `.skip` file and
re-run the script.

## Removed components

Multica and Nanitics were removed from the live cluster on 2026-12-13: the
workloads, ingresses, secrets, PVCs and the Keycloak `multica` client. Backups
of the database and secrets are in `~/Documents/odap-backups/multica-20261213/`.
The ODAP repo's `scripts/deploy-platform.sh` no longer deploys them.

`ingress-nginx` runs with `worker-processes: "4"` (set in the ODAP repo's
`infrastructure/helm/ingress-nginx/values.yaml`). With the default of one
worker per core (20 here), every config reload OOM-killed the 512Mi
controllers.
