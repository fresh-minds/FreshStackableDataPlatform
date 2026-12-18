#!/usr/bin/env bash
# The MCP server's Trino account and Secret platform-mcp (idempotent; prints no secret).
#
# - Adds account `mcp-server` with a random password to Secret trino-static-users
#   (Trino's static password provider; its password-file-updater picks it up).
#   On its own the account reads nothing: OPA only lets it act for a person
#   (opa/trino-mcp-impersonation.rego).
# - Puts the same password in Secret platform-mcp, key TRINO_PASSWORD.
# - With OM_TOKEN_FILE=<file>, also stores the OpenMetadata bot token (key OM_TOKEN),
#   see setup-om-bot.py.
set -euo pipefail
NS="${NS:-odap-platform}"
umask 077
tmp="$(mktemp -d)"
trap 'rm -rf -- "${tmp:?}"' EXIT

current="$(kubectl -n "$NS" get secret trino-static-users -o jsonpath='{.data.mcp-server}')"
if [ -n "$current" ]; then
  printf '%s' "$current" | base64 -d > "$tmp/pw"
  echo "trino-static-users: account mcp-server exists"
else
  python3 -c 'import secrets, sys; sys.stdout.write(secrets.token_urlsafe(32))' > "$tmp/pw"
  printf '{"data":{"mcp-server":"%s"}}' "$(base64 -w0 < "$tmp/pw")" > "$tmp/patch.json"
  kubectl -n "$NS" patch secret trino-static-users --type merge --patch-file "$tmp/patch.json" >/dev/null
  echo "trino-static-users: account mcp-server added"
fi

kubectl -n "$NS" get secret platform-mcp >/dev/null 2>&1 \
  || kubectl -n "$NS" create secret generic platform-mcp >/dev/null
kubectl -n "$NS" label secret platform-mcp app.kubernetes.io/name=platform-mcp app.kubernetes.io/part-of=odap-platform --overwrite >/dev/null
printf '{"data":{"TRINO_PASSWORD":"%s"}}' "$(base64 -w0 < "$tmp/pw")" > "$tmp/patch.json"
kubectl -n "$NS" patch secret platform-mcp --type merge --patch-file "$tmp/patch.json" >/dev/null
echo "platform-mcp: TRINO_PASSWORD set"

if [ -n "${OM_TOKEN_FILE:-}" ]; then
  printf '{"data":{"OM_TOKEN":"%s"}}' "$(tr -d '\n' < "$OM_TOKEN_FILE" | base64 -w0)" > "$tmp/patch.json"
  kubectl -n "$NS" patch secret platform-mcp --type merge --patch-file "$tmp/patch.json" >/dev/null
  echo "platform-mcp: OM_TOKEN set"
fi
