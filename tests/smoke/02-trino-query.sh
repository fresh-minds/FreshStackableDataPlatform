#!/usr/bin/env bash
# Smoke test 02 — Trino + OPA staan op en accepteren een eenvoudige query.
#
# Vereist: fase 0 + 1 + 2 + 3 zijn applied.
#
# Stappen:
#   1. TrinoCluster + OpaCluster pods Ready
#   2. OPA-bundle ConfigMap aanwezig met juiste label
#   3. OPA decision-endpoint antwoordt op `data.trino.allow` (in-cluster curl)
#   4. SHOW CATALOGS via static-auth user retourneert minimaal: bronze, silver, gold, sensitive
#   5. SELECT 1 werkt
set -euo pipefail
# shellcheck source=_kube_run.sh
source "$(dirname "$0")/_kube_run.sh"

NS="${NS:-uwv-platform}"
SMOKE_USER="${SMOKE_USER:-smoketest}"
# Default: the live password from Secret trino-static-users.
SMOKE_PASSWORD="${SMOKE_PASSWORD:-$(kubectl -n "$NS" get secret trino-static-users \
  -o jsonpath="{.data.$SMOKE_USER}" | base64 -d)}"

log()  { printf '\033[1;34m  ==>\033[0m %s\n' "$*"; }
pass() { printf '\033[1;32m  OK\033[0m  %s\n' "$*"; }
fail() { printf '\033[1;31m  FAIL\033[0m %s\n' "$*" >&2; exit 1; }

# 1. Pods Ready
log "Trino-coordinator + worker Ready"
kubectl -n "$NS" rollout status statefulset/uwv-trino-coordinator-default --timeout=5m >/dev/null \
  || fail "Trino-coordinator niet Ready"
kubectl -n "$NS" rollout status statefulset/uwv-trino-worker-default --timeout=5m >/dev/null \
  || fail "Trino-worker niet Ready"
pass "Trino-coordinator + worker pods Ready"

log "OPA cluster Ready"
kubectl -n "$NS" rollout status daemonset/uwv-opa-server-default --timeout=5m >/dev/null 2>&1 \
  || kubectl -n "$NS" rollout status statefulset/uwv-opa-server-default --timeout=5m >/dev/null \
  || fail "OPA niet Ready (geen daemonset of statefulset uwv-opa-server-default)"
pass "OPA pods Ready"

# 2. Bundle-ConfigMap aanwezig + correct gelabeld
log "OPA-bundle ConfigMap"
if ! kubectl -n "$NS" get configmap opa-trino-bundle >/dev/null 2>&1; then
  fail "ConfigMap opa-trino-bundle ontbreekt"
fi
if [[ "$(kubectl -n "$NS" get configmap opa-trino-bundle -o jsonpath='{.metadata.labels.opa\.stackable\.tech/bundle}')" != "true" ]]; then
  fail "Label opa.stackable.tech/bundle=true ontbreekt op ConfigMap"
fi
pass "ConfigMap opa-trino-bundle correct gelabeld"

# 3. OPA decision endpoint
log "OPA decision endpoint /v1/data/trino/allow"
opa_result=$(smoke_kubectl_run -n "$NS" run opa-smoke-$RANDOM \
  --image=curlimages/curl:8.10.1 --rm -i --restart=Never --quiet -- \
  curl -fsS --max-time 10 \
    -H 'Content-Type: application/json' \
    -X POST "http://uwv-opa-server.${NS}.svc.cluster.local:8081/v1/data/trino/allow" \
    -d '{"input":{"context":{"identity":{"user":"smoketest"}},"action":{"operation":"ExecuteQuery"}}}' \
  2>/dev/null || true)
if echo "$opa_result" | grep -q '"result": *true'; then
  pass "OPA antwoordt allow:true voor authenticated user"
else
  fail "OPA decision response: $opa_result"
fi

# Anonymous user → moet deny krijgen
opa_anon=$(smoke_kubectl_run -n "$NS" run opa-smoke-anon-$RANDOM \
  --image=curlimages/curl:8.10.1 --rm -i --restart=Never --quiet -- \
  curl -fsS --max-time 10 \
    -H 'Content-Type: application/json' \
    -X POST "http://uwv-opa-server.${NS}.svc.cluster.local:8081/v1/data/trino/allow" \
    -d '{"input":{"context":{"identity":{"user":""}},"action":{"operation":"ExecuteQuery"}}}' \
  2>/dev/null || true)
if echo "$opa_anon" | grep -q '"result": *false'; then
  pass "OPA antwoordt allow:false voor anonymous user (default-deny werkt)"
else
  fail "OPA antwoord op anonymous niet zoals verwacht: $opa_anon"
fi

# Stackable 26.3 trino-server image bundles geen CLI meer; query via REST
# (stdin-streamed python helper, gebruikt alleen stdlib in de trino-pod).
# Trino authenticates every caller since 2026-12-17 (password for service
# accounts, Keycloak JWT for people).
TRINO_HELPER="$(dirname "$0")/_trino_query.py"
trino_exec() {   # sql [user] [password]
  kubectl -n "$NS" exec -i statefulset/uwv-trino-coordinator-default -c trino -- \
    env TRINO_USER="${2:-$SMOKE_USER}" TRINO_PASSWORD="${3-$SMOKE_PASSWORD}" \
    TRINO_SERVER="https://localhost:8443" ${4:+TRINO_AS_USER="$4"} \
    python3 - "$1" <"$TRINO_HELPER"
}

# 3b. Authentication is enforced
log "Authentication enforced"
if trino_exec "SELECT 1" "$SMOKE_USER" "" >/dev/null 2>&1; then
  fail "query without a password was accepted"
fi
pass "no credentials: refused"
if trino_exec "SELECT 1" "$SMOKE_USER" "wrong-password" >/dev/null 2>&1; then
  fail "query with a wrong password was accepted"
fi
pass "wrong password: refused"
if trino_exec "SELECT 1" "$SMOKE_USER" "$SMOKE_PASSWORD" "data.steward" >/dev/null 2>&1; then
  fail "smoketest could act as data.steward (impersonation)"
fi
pass "acting as another user: refused"

# 4. SHOW CATALOGS via REST
log "SHOW CATALOGS via static-auth"
catalog_out=$(trino_exec "SHOW CATALOGS" 2>&1 || true)

for c in bronze silver gold sensitive; do
  if echo "$catalog_out" | grep -qx "$c"; then
    pass "catalog $c aanwezig"
  else
    fail "catalog $c ontbreekt — output:\n$catalog_out"
  fi
done

# 5. SELECT 1
log "SELECT 1 via static-auth"
select_out=$(trino_exec "SELECT 1" 2>&1 || true)
if echo "$select_out" | grep -qx '1'; then
  pass "SELECT 1 → 1"
else
  fail "SELECT 1 onverwacht: $select_out"
fi

echo
pass "smoke 02-trino-query: alle checks groen"
