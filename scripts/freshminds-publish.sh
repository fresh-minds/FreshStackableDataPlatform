#!/usr/bin/env bash
# Publiceer de lokale k3d-deployment op *.freshminds.freshstackable.com,
# bereikbaar voor tailnet-leden (Tailscale). Zie infrastructure/freshminds/.
#
# Architectuur:
#   collaborator → Azure DNS (*.freshminds.freshstackable.com → tailnet-IP)
#     → Tailscale → `tailscale serve --tcp 443` op deze machine
#     → k3d serverlb :8443 → ingress-nginx → service.
#
# Wat dit script doet (idempotent, her-runbaar):
#   1. ClusterIssuer (Let's Encrypt DNS-01 via Azure DNS) + wildcard-certs
#   2. Kloont elke *.uwv-platform.local Ingress naar een -freshminds
#      evenknie met herschreven hosts + wildcard-TLS
#   3. CoreDNS-zone freshminds.freshstackable.com → ingress-nginx (in-cluster
#      resolutie voor OIDC-backchannel op de publieke hostnames)
#   4. Flipt KC_HOSTNAME naar https://keycloak.freshminds.freshstackable.com
#      (browser-visible URL; backchannel blijft dynamisch — cloud-mode-patroon)
#   5. Voegt freshminds redirect-URIs toe aan Keycloak-clients
#
# LET OP: `make bootstrap` (helm upgrade keycloak) reset KC_HOSTNAME naar de
# .local-waarde — draai daarna dit script opnieuw.
#
# Vereisten vooraf (eenmalig):
#   - infrastructure/freshminds/cluster-issuer.yaml: FILL-ME velden ingevuld
#   - ACME_EMAIL (contactadres voor Let's Encrypt), bijv. in scripts/freshminds/env.sh
#   - Secret azuredns-config in namespace cert-manager (SP client-secret);
#     wordt hier aangemaakt als AZURE_DNS_CLIENT_SECRET gezet is (bijv. via
#     scripts/freshminds/env.sh, gitignored)
#   - Wildcard A-record *.freshminds.freshstackable.com → tailnet-IP
#   - `tailscale up` + `tailscale serve --bg --tcp 443 tcp://localhost:8443`
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

OLD_SUFFIX="uwv-platform.local"
NEW_SUFFIX="freshminds.freshstackable.com"
KC_PUBLIC_URL="https://keycloak.${NEW_SUFFIX}"

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32mOK\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mFAIL\033[0m %s\n' "$*" >&2; exit 1; }

# ---- guards -----------------------------------------------------------
ctx="$(kubectl config current-context 2>/dev/null || true)"
[[ "$ctx" == k3d-* ]] || die "kubectl context '$ctx' is geen k3d-cluster. Run 'make cluster'."

[[ -f "scripts/freshminds/env.sh" ]] && source "scripts/freshminds/env.sh"

if grep -q "FILL-ME" infrastructure/freshminds/cluster-issuer.yaml; then
  die "cluster-issuer.yaml bevat nog FILL-ME placeholders. Vul subscription/tenant/client/RG in (zie header)."
fi

# ---- 0. azuredns SP-secret --------------------------------------------
if [[ -n "${AZURE_DNS_CLIENT_SECRET:-}" ]]; then
  log "Secret azuredns-config (cert-manager) aanmaken/updaten"
  kubectl -n cert-manager create secret generic azuredns-config \
    --from-literal=client-secret="${AZURE_DNS_CLIENT_SECRET}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ok "azuredns-config secret up-to-date"
elif ! kubectl -n cert-manager get secret azuredns-config >/dev/null 2>&1; then
  die "Secret cert-manager/azuredns-config ontbreekt en AZURE_DNS_CLIENT_SECRET is niet gezet (scripts/freshminds/env.sh)."
fi

# ---- 1. issuer + wildcard certs ---------------------------------------
log "ClusterIssuer + wildcard-Certificates toepassen"
sed "s|__ACME_EMAIL__|${ACME_EMAIL:?ACME_EMAIL ontbreekt (zet het in scripts/freshminds/env.sh)}|" \
  infrastructure/freshminds/cluster-issuer.yaml | kubectl apply -f -
kubectl apply -f infrastructure/freshminds/certificates.yaml

# ---- 2. ingress-klonen -------------------------------------------------
# Elke live Ingress met een *.uwv-platform.local host krijgt een
# "-freshminds" kloon: hosts + annotation-URLs herschreven (incl. :8443 →
# poortloos), TLS omgezet naar het wildcard-secret. cert-manager-annotaties
# worden gestript zodat er geen per-host schaduw-certs ontstaan.
log "Ingresses klonen naar *.${NEW_SUFFIX}"
count=0
while IFS=$'\t' read -r ns name; do
  [[ "$name" == *-freshminds ]] && continue
  kubectl -n "$ns" get ingress "$name" -o json \
    | jq 'del(.metadata.uid, .metadata.resourceVersion, .metadata.creationTimestamp,
              .metadata.generation, .metadata.managedFields, .status,
              .metadata.annotations["kubectl.kubernetes.io/last-applied-configuration"],
              .metadata.annotations["cert-manager.io/cluster-issuer"])
          | .metadata.name += "-freshminds"
          | .metadata.labels["uwv-platform/freshminds-clone"] = "true"' \
    | sed -e "s/${OLD_SUFFIX}:8443/${NEW_SUFFIX}/g" \
          -e "s/${OLD_SUFFIX}/${NEW_SUFFIX}/g" \
    | jq '.spec.tls = [{"hosts": ([.spec.rules[].host] | unique),
                        "secretName": "freshminds-wildcard-tls"}]' \
    | kubectl apply -f - >/dev/null
  count=$((count+1))
done < <(kubectl get ingress -A -o json \
          | jq -r --arg suf "$OLD_SUFFIX" \
              '.items[] | select(any(.spec.rules[]?.host; endswith($suf)))
               | [.metadata.namespace, .metadata.name] | @tsv')
ok "${count} ingress-klonen toegepast"

# ---- 3. CoreDNS-zone voor in-cluster resolutie -------------------------
# Publieke freshminds-URLs zijn poortloos (:443). keycloak-external exposet
# alleen 8443, dus deze zone wijst naar de ingress-nginx-controller Service
# (die wél op 443 luistert). Merge als extra key in coredns-custom naast de
# bestaande uwv-platform.local-zone (zie scripts/deploy-platform.sh).
log "CoreDNS-zone *.${NEW_SUFFIX} → ingress-nginx-controller"
INGRESS_IP=$(kubectl -n ingress-nginx get svc ingress-nginx-controller -o jsonpath='{.spec.clusterIP}')
[[ -n "$INGRESS_IP" && "$INGRESS_IP" != "None" ]] || die "ingress-nginx-controller ClusterIP niet gevonden"
zone_escaped=$(printf '%s' "$NEW_SUFFIX" | sed 's/\./\\\\./g')
server_block="${NEW_SUFFIX}:53 {
    errors
    cache 30
    template IN A ${NEW_SUFFIX} {
        match .*\\.${zone_escaped}
        answer \"{{ .Name }} 60 IN A ${INGRESS_IP}\"
        fallthrough
    }
    template IN AAAA ${NEW_SUFFIX} {
        match .*\\.${zone_escaped}
        rcode NOERROR
        fallthrough
    }
    # Niet-A/AAAA queries (SOA/TXT/NS) moeten upstream: cert-manager's DNS-01
    # self-check doet een SOA-lookup op _acme-challenge.* en krijgt anders
    # SERVFAIL (geen plugin in dit block handelt die qtypes af).
    forward . /etc/resolv.conf
}
"
kubectl -n kube-system get configmap coredns-custom -o json \
  | jq --arg key "${NEW_SUFFIX}.server" --arg val "$server_block" '.data[$key] = $val
      | del(.metadata.resourceVersion, .metadata.uid, .metadata.creationTimestamp,
            .metadata.annotations["kubectl.kubernetes.io/last-applied-configuration"],
            .metadata.managedFields)' \
  | kubectl apply -f - >/dev/null
kubectl -n kube-system rollout restart deployment coredns >/dev/null
kubectl -n kube-system rollout status deployment coredns --timeout=60s >/dev/null
ok "CoreDNS routet *.${NEW_SUFFIX} → ${INGRESS_IP} (in-cluster)"

# ---- 4. Keycloak browser-hostname flippen ------------------------------
# Zelfde patroon als values-{aks,stackit}.yaml: KC_HOSTNAME = publieke URL,
# STRICT_BACKCHANNEL=false laat in-cluster verkeer op .local doorlopen.
# kubectl-set-env i.p.v. helm-upgrade: chirurgisch, geen list-merge-gedoe met
# extraEnvVars/secretKeyRefs. Nadeel: helm-drift — 'make bootstrap' reset dit.
current_kc=$(kubectl -n uwv-auth get statefulset keycloak \
  -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="KC_HOSTNAME")].value}' 2>/dev/null || true)
if [[ "$current_kc" == "$KC_PUBLIC_URL" ]]; then
  ok "KC_HOSTNAME staat al op ${KC_PUBLIC_URL}"
else
  log "KC_HOSTNAME: '${current_kc}' → '${KC_PUBLIC_URL}' (keycloak herstart)"
  kubectl -n uwv-auth set env statefulset/keycloak "KC_HOSTNAME=${KC_PUBLIC_URL}"
  kubectl -n uwv-auth rollout status statefulset/keycloak --timeout=300s
  ok "Keycloak draait met publieke hostname"
fi

# ---- 5. redirect-URIs van bestaande clients bijwerken ------------------
log "Keycloak-clients patchen (redirect-URIs + web-origins)"
bash scripts/patch-keycloak-embed-redirects.sh

# ---- klaar --------------------------------------------------------------
cat <<EOF

$(ok "freshminds-publicatie toegepast.")

Host-kant checklist (buiten dit script om):
  1. tailscale up                                  # eenmalig, sudo
  2. tailscale serve --bg --tcp 443 tcp://localhost:8443
  3. Wildcard A-record *.${NEW_SUFFIX} → \$(tailscale ip -4)
  4. Collaborators uitnodigen: https://login.tailscale.com/admin/users

Certificaat-status volgen:
  kubectl get certificate -A -w

URLs (tailnet-only):
  https://platform.${NEW_SUFFIX}      (portal; airflow/jupyter/grafana via paths)
  https://keycloak.${NEW_SUFFIX}
  https://superset.${NEW_SUFFIX}
  https://openmetadata.${NEW_SUFFIX}
EOF
