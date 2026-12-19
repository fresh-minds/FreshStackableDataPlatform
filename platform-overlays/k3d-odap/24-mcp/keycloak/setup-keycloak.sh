#!/usr/bin/env bash
# Keycloak (realm odap) for the platform MCP server (FS ADR-0015). Idempotent.
#
# 1. Client scope `mcp`: shown on the consent screen ("read-only, as you"); adds
#    the MCP server's URL to the access token's audience, plus sub and
#    preferred_username (the person the server queries Trino as). It is a realm
#    default *optional* scope: a client gets it only when it asks for scope
#    `mcp`, which MCP clients do (they read it from the server's
#    protected-resource metadata). Tokens of other clients never carry it.
# 2. Anonymous dynamic client registration (RFC 7591), which MCP clients use to
#    register themselves: redirect URIs only on known AI-client hosts (Trusted
#    Hosts), consent required, at most 1000 clients, and besides the realm
#    defaults only scopes mcp and offline_access.
# 3. Client policy for clients registered that way: PKCE (S256) required, no
#    implicit flow, no password grant, consent required.
#
# Runs kcadm inside the Keycloak pod with the admin credentials from the pod's
# environment; prints no secret.
set -euo pipefail
NS="${NS:-odap-auth}"
POD="${POD:-keycloak-0}"
REALM="${REALM:-odap}"
RESOURCE="${MCP_RESOURCE_URL:-https://platform.eu-sovereigndataplatform.com/mcp}"
TRUSTED_HOSTS="${MCP_TRUSTED_HOSTS:-claude.ai,claude.com,chatgpt.com,localhost,127.0.0.1,vscode.dev,insiders.vscode.dev,anysphere.cursor-retrieval}"
MAX_CLIENTS="${MCP_MAX_CLIENTS:-1000}"
CONSENT="${MCP_CONSENT_TEXT:-Use the EU Sovereign Data Platform on your behalf: read the catalog and query data as you (read-only)}"

kc() {  # run a bash snippet with a logged-in kcadm (function k) inside the pod
  kubectl -n "$NS" exec -i "$POD" -c keycloak -- env REALM="$REALM" RESOURCE="$RESOURCE" \
    TRUSTED_HOSTS="$TRUSTED_HOSTS" MAX_CLIENTS="$MAX_CLIENTS" CONSENT="$CONSENT" bash -c '
set -euo pipefail
KC=/opt/bitnami/keycloak/bin/kcadm.sh; [ -x "$KC" ] || KC=/opt/keycloak/bin/kcadm.sh
CFG=$(mktemp); trap "rm -f -- \"$CFG\"" EXIT
k() { "$KC" "$@" --config "$CFG"; }
k config credentials --server http://localhost:8080 --realm master --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null 2>&1
'"$1"
}

echo "1. client scope mcp"
kc '
SID=$(k get client-scopes -r "$REALM" --fields id,name --format csv --noquotes | awk -F, "\$2==\"mcp\"{print \$1}")
if [ -z "$SID" ]; then
  SID=$(k create client-scopes -r "$REALM" -i -s name=mcp -s protocol=openid-connect \
    -s "description=Platform MCP server (FS ADR-0015): token audience $RESOURCE" \
    -s "attributes.\"include.in.token.scope\"=true" -s "attributes.\"display.on.consent.screen\"=true" \
    -s "attributes.\"consent.screen.text\"=$CONSENT")
  echo "   created"
else
  k update client-scopes/$SID -r "$REALM" -s "attributes.\"consent.screen.text\"=$CONSENT" \
    -s "attributes.\"include.in.token.scope\"=true" -s "attributes.\"display.on.consent.screen\"=true"
  echo "   exists, attributes updated"
fi
MID=$(k get client-scopes/$SID/protocol-mappers/models -r "$REALM" --fields id,name --format csv --noquotes | awk -F, "\$2==\"mcp-audience\"{print \$1}")
if [ -z "$MID" ]; then
  k create client-scopes/$SID/protocol-mappers/models -r "$REALM" -s name=mcp-audience -s protocol=openid-connect \
    -s protocolMapper=oidc-audience-mapper -s "config.\"included.custom.audience\"=$RESOURCE" \
    -s "config.\"access.token.claim\"=true" -s "config.\"id.token.claim\"=false" -s "config.\"introspection.token.claim\"=true"
  echo "   audience mapper created"
fi
# The scope carries the identity the MCP server needs, whatever other scopes
# the registered client has: sub (this realm predates Keycloak 25, so it has no
# "basic" scope, which is where sub comes from now) and preferred_username.
MAPPERS=$(k get client-scopes/$SID/protocol-mappers/models -r "$REALM" --fields name --format csv --noquotes)
if ! printf "%s\n" "$MAPPERS" | grep -qx mcp-sub; then
  k create client-scopes/$SID/protocol-mappers/models -r "$REALM" -s name=mcp-sub -s protocol=openid-connect \
    -s protocolMapper=oidc-sub-mapper -s "config.\"access.token.claim\"=true" -s "config.\"introspection.token.claim\"=true"
  echo "   sub mapper created"
fi
if ! printf "%s\n" "$MAPPERS" | grep -qx mcp-username; then
  k create client-scopes/$SID/protocol-mappers/models -r "$REALM" -s name=mcp-username -s protocol=openid-connect \
    -s protocolMapper=oidc-usermodel-attribute-mapper -s "config.\"user.attribute\"=username" \
    -s "config.\"claim.name\"=preferred_username" -s "config.\"jsonType.label\"=String" \
    -s "config.\"access.token.claim\"=true" -s "config.\"id.token.claim\"=true" \
    -s "config.\"introspection.token.claim\"=true" -s "config.\"userinfo.token.claim\"=true"
  echo "   preferred_username mapper created"
fi
if ! k get realms/$REALM/default-optional-client-scopes --fields name --format csv --noquotes | grep -qx mcp; then
  k update realms/$REALM/default-optional-client-scopes/$SID -r "$REALM" -n
  echo "   added to the realm default optional scopes"
fi
'

echo "2. anonymous dynamic client registration"
kc '
policy_id() { k get components -r "$REALM" -q type=org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy \
  --fields id,subType,providerId --format csv --noquotes | awk -F, -v p="$1" "\$2==\"anonymous\" && \$3==p {print \$1}"; }
hosts_json="[\"$(printf "%s" "$TRUSTED_HOSTS" | sed "s/,/\",\"/g")\"]"
TH=$(policy_id trusted-hosts)
k update components/$TH -r "$REALM" -s "config.\"trusted-hosts\"=$hosts_json" \
  -s "config.\"host-sending-registration-request-must-match\"=[\"false\"]" -s "config.\"client-uris-must-match\"=[\"true\"]"
MC=$(policy_id max-clients)
k update components/$MC -r "$REALM" -s "config.\"max-clients\"=[\"$MAX_CLIENTS\"]"
# MCP clients register with scope "mcp" (from the protected-resource metadata),
# which Keycloak assigns as a default scope; also allow offline_access, which
# connectors ask for to stay connected. Realm default scopes stay allowed.
# Keycloak 25 adds its new scope "basic" to every registration that names
# scopes; this realm predates it, so it must be allowed explicitly. Many
# clients also register with "openid", which is a protocol scope, not a
# Keycloak client scope. A scope that does not exist is allowed here and then
# ignored, so neither one breaks a registration.
CS=$(policy_id allowed-client-templates)
k update components/$CS -r "$REALM" -s "config.\"allowed-client-scopes\"=[\"mcp\",\"offline_access\",\"basic\",\"openid\"]" \
  -s "config.\"allow-default-scopes\"=[\"true\"]"
echo "   trusted hosts: $TRUSTED_HOSTS; max clients: $MAX_CLIENTS; extra scopes: mcp, offline_access, basic, openid"
'

echo "3. client policy mcp-dynamic-clients"
umask 077
tmp="$(mktemp -d)"
trap 'rm -rf -- "${tmp:?}"' EXIT
kc 'k get realms/$REALM/client-policies/profiles' > "$tmp/profiles.json"
kc 'k get realms/$REALM/client-policies/policies' > "$tmp/policies.json"
python3 - "$tmp" <<'PY'
import json, sys, pathlib
d = pathlib.Path(sys.argv[1])
profile = {"name": "mcp-dynamic-clients",
           "description": "Clients that MCP clients (AI assistants) register themselves (FS ADR-0015).",
           "executors": [{"executor": e, "configuration": {"auto-configure": "true"}}
                         for e in ("pkce-enforcer", "consent-required", "reject-implicit-grant", "reject-ropc-grant")]}
policy = {"name": "mcp-dynamic-clients", "enabled": True,
          "description": "Anonymously registered clients: PKCE S256, consent, no implicit flow, no password grant.",
          "conditions": [{"condition": "client-updater-context",
                          "configuration": {"update-client-source": ["ByAnonymous"]}}],
          "profiles": ["mcp-dynamic-clients"]}
for name, key, item in (("profiles.json", "profiles", profile), ("policies.json", "policies", policy)):
    doc = json.loads((d / name).read_text() or "{}")
    doc[key] = [x for x in doc.get(key) or [] if x.get("name") != item["name"]] + [item]
    doc.pop("globalProfiles", None)
    (d / name).write_text(json.dumps(doc))
PY
kc 'cat > /tmp/mcp-profiles.json; k update realms/$REALM/client-policies/profiles -f /tmp/mcp-profiles.json; rm -f /tmp/mcp-profiles.json' < "$tmp/profiles.json"
kc 'cat > /tmp/mcp-policies.json; k update realms/$REALM/client-policies/policies -f /tmp/mcp-policies.json; rm -f /tmp/mcp-policies.json' < "$tmp/policies.json"
echo "   PKCE S256 + consent required, implicit flow and password grant refused"
echo "done"
