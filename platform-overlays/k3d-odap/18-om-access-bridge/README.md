# om-access-bridge on the live cluster

The bridge itself comes from the ODAP repo (`platform/18-om-access-bridge/`):
the request page at `/access-request-api/`, OpenMetadata 2.x Data Access
Requests, the Keycloak role sync and the OPA grants ConfigMap. This folder
holds only what differs on the live cluster, which sits behind Caddy on
`*.eu-sovereigndataplatform.com`.

```bash
ODAP=~/Documents/Codex/2026-10-20/can-x20/work/open-data-analytics-platform
(cd "$ODAP/platform/18-om-access-bridge" && ./build-and-load.sh && kubectl apply -k .)
kubectl -n odap-platform patch configmap om-access-bridge-config --type merge --patch-file config-patch.yaml
kubectl apply -f ingress-public.yaml
kubectl -n odap-platform rollout restart deploy/om-access-bridge
```

| File | Why |
|---|---|
| `ingress-public.yaml` | Public host. Only the page and `/api/*`, behind the portal oauth2-proxy (`auth-url`), which passes the user's Keycloak access token. |
| `config-patch.yaml` | The token issuer and the OpenMetadata UI link use the public domain. |

Secret `om-access-bridge-secret` holds `OM_BOT_TOKEN`: today the token of
OpenMetadata's `McpApplicationBot` (the only bot with impersonation enabled).
Replace it with a dedicated bot (see the ODAP README of the bridge).
