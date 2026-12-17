#!/usr/bin/env bash
# Smoke test 07 — OpenMetadata draait, classifications geladen.
#
# Voorwaarden:
#   - infrastructure/helm/opensearch + openmetadata Helm installed (uwv-meta ns)
#   - platform/13-openmetadata-config applied → init-Job complete
set -euo pipefail
# shellcheck source=_kube_run.sh
source "$(dirname "$0")/_kube_run.sh"

NS="${NS:-uwv-meta}"

log()  { printf '\033[1;34m  ==>\033[0m %s\n' "$*"; }
pass() { printf '\033[1;32m  OK\033[0m  %s\n' "$*"; }
fail() { printf '\033[1;31m  FAIL\033[0m %s\n' "$*" >&2; exit 1; }

# 1. OpenSearch Ready
log "OpenSearch single-node Ready"
kubectl -n "$NS" rollout status statefulset/opensearch-uwv-master --timeout=10m >/dev/null 2>&1 \
  || fail "OpenSearch (statefulset opensearch-uwv-master) niet Ready"
pass "OpenSearch Ready"

# 1a. OpenSearch Dashboards Ready
log "OpenSearch Dashboards Ready"
kubectl -n "$NS" rollout status deploy/opensearch-dashboards-uwv --timeout=10m >/dev/null 2>&1 \
  || fail "OpenSearch Dashboards (deploy/opensearch-dashboards-uwv) niet Ready"
pass "OpenSearch Dashboards Ready"

# 2. OpenMetadata Ready
log "OpenMetadata server Ready"
kubectl -n "$NS" rollout status deploy/openmetadata --timeout=10m >/dev/null 2>&1 \
  || kubectl -n "$NS" rollout status statefulset/openmetadata --timeout=10m >/dev/null 2>&1 \
  || fail "OpenMetadata pods niet Ready"
pass "OpenMetadata Ready"

# 3. Init-Job complete
log "Init-Job complete"
# The Job is deleted some time after it finishes (ttlSecondsAfterFinished),
# so only a Job that is still there and not Complete is a failure.
if ! kubectl -n "$NS" get job openmetadata-init >/dev/null 2>&1; then
  pass "openmetadata-init Job already cleaned up after finishing"
else
phase=$(kubectl -n "$NS" get job openmetadata-init -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}' 2>/dev/null || echo "")
if [[ "$phase" != "True" ]]; then
  log "Init-Job nog niet Complete; logs:"
  kubectl -n "$NS" logs job/openmetadata-init --tail=80 || true
  fail "openmetadata-init Job niet succesvol"
fi
pass "openmetadata-init Job Complete"
fi

# 4. Classifications via API
log "Classifications via REST API"

token=$(kubectl -n "$NS" get secret openmetadata-admin -o jsonpath='{.data.jwtToken}' | base64 -d)

# OM-image heeft geen 'curl'; query via tijdelijke curl-pod.
om_curl() {
  local path="$1"
  smoke_kubectl_run -n "$NS" run om-smoke-$RANDOM \
    --image=curlimages/curl:8.10.1 --rm -i --restart=Never --quiet -- \
    curl -fsS --max-time 30 \
      "http://openmetadata.uwv-meta.svc.cluster.local:8585${path}" \
      -H "Authorization: Bearer ${token}" 2>/dev/null || echo "{}"
}

# limit: the default page is 10; PII sorts 11th since OM 2.x added more.
classifications=$(om_curl "/api/v1/classifications?limit=100")

for c in PII Health Confidentiality BIO LegalBasis Doelbinding AI; do
  if echo "$classifications" | grep -qE "\"name\":\\s*\"$c\""; then
    pass "classification '$c' aanwezig"
  else
    fail "classification '$c' ontbreekt"
  fi
done

echo
pass "smoke 07-openmetadata-up: alle checks groen"
