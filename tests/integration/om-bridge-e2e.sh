#!/usr/bin/env bash
# End-to-end test of the data-product access request flow (ADR-0008):
# request -> refused self-approval -> owner approval -> Keycloak role + OPA
# grant -> revoke -> both gone. See om_bridge_e2e.py for the steps.
#
# It runs inside the om-access-bridge pod, with the bridge's code and bot.
# Needs a data product whose owning team has E2E_APPROVER as a member, and
# Keycloak + OpenMetadata users for both people.
#
#   E2E_DATA_PRODUCT=<data product FQN> bash tests/integration/om-bridge-e2e.sh
#
# Optional: E2E_REQUESTER (data.engineer), E2E_APPROVER (data.steward).
# Not part of `make smoke`: it takes about a minute and files a real request
# (it ends Revoked).
set -euo pipefail

NS="${BRIDGE_NS:-uwv-platform}"
: "${E2E_DATA_PRODUCT:?set E2E_DATA_PRODUCT=<data product FQN>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

pod=$(kubectl -n "$NS" get pods -l app.kubernetes.io/name=om-access-bridge \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
if [[ -z "$pod" ]]; then
  printf '\033[1;33mSKIP\033[0m om-access-bridge is not running\n'
  exit 0
fi

kubectl -n "$NS" cp "$HERE/om_bridge_e2e.py" "$pod:/tmp/om_bridge_e2e.py"
kubectl -n "$NS" exec "$pod" -- env \
  E2E_DATA_PRODUCT="$E2E_DATA_PRODUCT" \
  E2E_REQUESTER="${E2E_REQUESTER:-data.engineer}" \
  E2E_APPROVER="${E2E_APPROVER:-data.steward}" \
  python3 -W ignore /tmp/om_bridge_e2e.py all
