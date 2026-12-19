#!/usr/bin/env bash
# Smoke test 08 — OPA-decisions kloppen met de UWV-policies.
#
# Runt OPA-decision-calls (in-cluster via curl-pod) tegen een paar key-scenarios:
#
#   1. anonymous user             → allow=false (default-deny)
#   2. platform_admin op gold                             → allow=true (wildcard purpose)
#   3. data_steward CreateTable                            → allow=false (write alleen voor technische rollen)
#   4. gebruiker zonder can_see_pii + bsn-column          → columnMask retourneert masking-expr
#   5. rowFilters op een tabel                            → [] (geen filters gedefinieerd)
#   6. data_steward + diagnose-column (sensitive)         → columnMask = NULL
#
# Vereist: fase 0+1+2+3+9 (OpaCluster + bundle uit fase 9 deployed).
set -euo pipefail
# shellcheck source=_kube_run.sh
source "$(dirname "$0")/_kube_run.sh"

NS="${NS:-uwv-platform}"

log()  { printf '\033[1;34m  ==>\033[0m %s\n' "$*"; }
pass() { printf '\033[1;32m  OK\033[0m  %s\n' "$*"; }
fail() { printf '\033[1;31m  FAIL\033[0m %s\n' "$*" >&2; exit 1; }

OPA_URL="http://uwv-opa-server.${NS}.svc.cluster.local:8081"

curl_decide() {
  local path="$1"
  local body="$2"
  smoke_kubectl_run -n "$NS" run opa-smoke-$RANDOM \
    --image=curlimages/curl:8.10.1 --rm -i --restart=Never --quiet -- \
    curl -fsS --max-time 10 \
         -H 'Content-Type: application/json' \
         -X POST "${OPA_URL}/v1/data/${path}" \
         -d "$body" 2>/dev/null
}

# --- 1. Anonymous denied ---------------------------------------------
log "anonymous user op /data/trino/allow"
r=$(curl_decide trino/allow \
    '{"input":{"context":{"identity":{"user":"","groups":[]}},"action":{"operation":"ExecuteQuery"}}}')
echo "$r" | grep -q '"result": *false' \
  && pass "anonymous → allow=false" \
  || fail "anonymous: $r"

# --- 2. platform_admin (wildcard purpose) op gold → allow ---------------
log "platform_admin op gold.sales.orders → allow=true"
r=$(curl_decide trino/allow \
    '{"input":{"context":{"identity":{"user":"platform.admin","groups":["platform_admin"]}},"action":{"operation":"SelectFromColumns","resource":{"table":{"catalogName":"gold","schemaName":"sales","tableName":"orders"}}}}}')
echo "$r" | grep -q '"result": *true' \
  && pass "platform_admin → allow=true" \
  || fail "platform_admin: $r"

# --- 3. data_steward mag niet schrijven → deny ---------------------------
log "data_steward CreateTable op silver → allow=false (alleen data_engineer/platform_admin/smoketest schrijven)"
r=$(curl_decide trino/allow \
    '{"input":{"context":{"identity":{"user":"data.steward","groups":["data_steward"]}},"action":{"operation":"CreateTable","resource":{"table":{"catalogName":"silver","schemaName":"sales","tableName":"orders"}}}}}')
echo "$r" | grep -q '"result": *false' \
  && pass "data_steward write → allow=false" \
  || fail "data_steward write: $r"

# --- 4. gebruiker zonder can_see_pii + bsn-kolom → columnMask (R-AVG-07) --
log "gebruiker zonder rol + bsn → columnMask"
r=$(curl_decide trino/columnMask \
    '{"input":{"context":{"identity":{"user":"anon.reader","groups":[]}},"action":{"operation":"SelectFromColumns","resource":{"column":{"catalogName":"gold","schemaName":"sales","tableName":"customers","columnName":"bsn"}}}}}')
if echo "$r" | grep -q "concat('XXXXXX', substr(bsn, 7, 3))"; then
  pass "BSN gemaskeerd zonder can_see_pii"
else
  fail "BSN-mask onverwacht: $r"
fi

# --- 5. geen row filters gedefinieerd → [] -------------------------------
log "rowFilters op een willekeurige tabel → []"
r=$(curl_decide trino/rowFilters \
    '{"input":{"context":{"identity":{"user":"data.steward","groups":["data_steward"]}},"action":{"operation":"SelectFromColumns","resource":{"table":{"catalogName":"silver","schemaName":"sales","tableName":"orders"}}}}}')
if echo "$r" | grep -q '"result": *\[\]'; then
  pass "geen row-filter"
else
  fail "row-filter onverwacht: $r"
fi

# --- 6. data_steward + diagnose → NULL-mask ------------------------------
log "data_steward + diagnose-column → NULL-mask"
r=$(curl_decide trino/columnMask \
    '{"input":{"context":{"identity":{"user":"data.steward","groups":["data_steward"]}},"action":{"operation":"SelectFromColumns","resource":{"column":{"catalogName":"sensitive","schemaName":"wajong","tableName":"dossier","columnName":"diagnose"}}}}}')
if echo "$r" | grep -q '"expression": *"NULL"'; then
  pass "diagnose gemaskeerd als NULL voor data_steward"
else
  fail "diagnose-mask onverwacht: $r"
fi

echo
pass "smoke 08-opa-decisions: alle DoD-checks groen"
