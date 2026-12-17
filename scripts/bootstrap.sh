#!/usr/bin/env bash
# Bootstrap — installeer Helm-charts en Stackable-operators op een lege cluster.
#
# Mode: k3d (default) of aks. Selectie via --mode=<mode> of
# DEPLOYMENT_MODE env. Per-chart values worden gestapeld:
#   infrastructure/helm/<chart>/values.yaml          (mode-agnostic base)
#   infrastructure/helm/<chart>/values-<mode>.yaml   (mode-specific overlay)
#
# Volgorde:
#   1. cert-manager (CRDs first, --wait)
#   2. ClusterIssuer (self-signed CA voor *.${PLATFORM_DOMAIN})
#   3. ingress-nginx
#   4. PostgreSQL (gedeeld voor HMS, Airflow, Superset, OpenMetadata, Keycloak)
#   5. MinIO (S3-compatible, single-node)
#   6. Keycloak (OIDC IdP, met UWV-realm via ConfigMap-import)
#   7. Prometheus stack (incl. Grafana)
#   8. Stackable Data Platform 26.11 operators
#
# Idempotent: helm upgrade --install per chart; ConfigMaps en kubectl apply
# zijn ook idempotent.
#
# Eindresultaat: alle kruisbestuiving-services draaien; Stackable-CRDs zijn
# beschikbaar; klaar voor `make deploy-platform` (fase 2+).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Mode handling (--mode, DEPLOYMENT_MODE, context validation, PLATFORM_DOMAIN).
# shellcheck source=lib/mode.sh
source "${ROOT}/scripts/lib/mode.sh"
parse_mode_args "$@"
require_context
require_storage_class

# Versies — bewust vastgepind; updates via PR.
CERT_MANAGER_VERSION="${CERT_MANAGER_VERSION:-v1.16.2}"
INGRESS_NGINX_VERSION="${INGRESS_NGINX_VERSION:-4.11.3}"
POSTGRES_VERSION="${POSTGRES_VERSION:-16.0.6}"
MINIO_VERSION="${MINIO_VERSION:-5.3.0}"
SEAWEEDFS_VERSION="${SEAWEEDFS_VERSION:-4.29.0}"
KEYCLOAK_VERSION="${KEYCLOAK_VERSION:-22.2.6}"
PROM_VERSION="${PROM_VERSION:-65.5.1}"
OPENSEARCH_VERSION="${OPENSEARCH_VERSION:-2.27.1}"
OPENSEARCH_DASHBOARDS_VERSION="${OPENSEARCH_DASHBOARDS_VERSION:-2.26.0}"
# OpenSearch 3.x for OpenMetadata only (OM 2.1 needs >= 3.4); chart 3.11.0 = OpenSearch 3.10.1.
OPENSEARCH_OM_VERSION="${OPENSEARCH_OM_VERSION:-3.11.0}"
OPENMETADATA_VERSION="${OPENMETADATA_VERSION:-2.1.2}"
VECTOR_VERSION="${VECTOR_VERSION:-0.36.1}"
OAUTH2_PROXY_VERSION="${OAUTH2_PROXY_VERSION:-10.6.0}"

# Voorvereisten check
command -v helm >/dev/null     || error "helm niet gevonden"
command -v kubectl >/dev/null  || error "kubectl niet gevonden"
command -v stackablectl >/dev/null || error "stackablectl niet gevonden — zie scripts/doctor.sh"

warn "Dev-only credentials in dit bootstrap. NIET gebruiken in productie. Zie infrastructure/helm/*/values.yaml."

# 0a. Persistente CA op de host (één keer gegenereerd, hergebruikt op elke
# bootstrap). Geseed't in stap 1b naar Secret uwv-platform-ca; cert-manager's
# uwv-platform-issuer tekent alle leaf-certs ermee. Doordat de CA *niet*
# regenereert op `make clean && make cluster && make bootstrap`, blijft de
# in je OS-keychain vertrouwde CA (`make trust-ca`) geldig over cluster-wipes.
CA_DIR="${UWV_CA_DIR:-${HOME}/.config/uwv-platform/ca}"
CA_CRT="${CA_DIR}/tls.crt"
CA_KEY="${CA_DIR}/tls.key"

if [[ ! -f "$CA_CRT" || ! -f "$CA_KEY" ]]; then
  log "Genereer persistente CA in ${CA_DIR}"
  mkdir -p "$CA_DIR"
  chmod 700 "$CA_DIR"
  # ECDSA P-256, 10 jaar, basicConstraints CA:TRUE — match het profiel dat
  # cert-manager voorheen genereerde via cluster-issuer.yaml.
  openssl ecparam -name prime256v1 -genkey -noout -out "$CA_KEY"
  openssl req -x509 -new -nodes -key "$CA_KEY" -sha256 -days 3650 \
    -subj "/O=UWV Reference Platform/O=Dev \\/ Self-Signed/CN=UWV Reference Platform Self-Signed CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out "$CA_CRT"
  chmod 600 "$CA_KEY"
  warn "Eerste run: import de CA met 'make trust-ca' om de browser-warning weg te krijgen."
else
  log "Hergebruik persistente CA uit ${CA_DIR}"
fi

# Spiegelkopie voor bestaande Makefile-conventie ($HOME/.uwv-platform-ca.crt
# wordt door `make dbt-docs` als REQUESTS_CA_BUNDLE gebruikt).
cp "$CA_CRT" "${HOME}/.uwv-platform-ca.crt"

# 0. Helm repo's
log "Helm repos toevoegen / updaten"
helm repo add jetstack https://charts.jetstack.io >/dev/null
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx >/dev/null
helm repo add bitnami https://charts.bitnami.com/bitnami >/dev/null
helm repo add minio https://charts.min.io/ >/dev/null
helm repo add seaweedfs https://seaweedfs.github.io/seaweedfs/helm >/dev/null
helm repo add oauth2-proxy https://oauth2-proxy.github.io/manifests >/dev/null
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo add opensearch https://opensearch-project.github.io/helm-charts/ >/dev/null
helm repo add open-metadata https://helm.open-metadata.org/ >/dev/null
helm repo add vector https://helm.vector.dev >/dev/null
helm repo update >/dev/null

# 1. cert-manager
log "Install cert-manager ${CERT_MANAGER_VERSION}"
helm upgrade --install cert-manager jetstack/cert-manager \
  --namespace cert-manager --create-namespace \
  --version "${CERT_MANAGER_VERSION}" \
  $(chart_value_args cert-manager) \
  --force-conflicts \
  --wait --timeout 5m

# 1a. Legacy cleanup: oude cert-manager-managed CA-Certificate (uit een
# eerdere versie van cluster-issuer.yaml). Verwijderen voorkomt dat
# cert-manager onze host-managed Secret in stap 1b overschrijft.
kubectl -n cert-manager delete certificate uwv-platform-ca --ignore-not-found=true >/dev/null 2>&1 || true
kubectl delete clusterissuer selfsigned-bootstrap --ignore-not-found=true >/dev/null 2>&1 || true

# 1b. CA-Secret zaaien vanuit ${CA_DIR}. cert-manager's CA-issuer leest
# tls.crt + tls.key uit dit Secret om alle leaf-certs te tekenen.
# Detecteer eerst of de CA in de cluster afwijkt van de host-CA — als dat zo
# is moeten leaf-certs opnieuw worden uitgegeven (stap 2a).
PREV_CLUSTER_CA="$(kubectl -n cert-manager get secret uwv-platform-ca \
  -o jsonpath='{.data.tls\.crt}' 2>/dev/null | base64 -d 2>/dev/null || true)"
HOST_CA_BODY="$(cat "$CA_CRT")"
CA_CHANGED="no"
if [[ -n "$PREV_CLUSTER_CA" && "$PREV_CLUSTER_CA" != "$HOST_CA_BODY" ]]; then
  CA_CHANGED="yes"
  warn "Cluster-CA wijkt af van host-CA — leaf-certs worden opnieuw uitgegeven."
fi

log "Apply uwv-platform CA secret (vanuit ${CA_DIR})"
kubectl create secret tls uwv-platform-ca \
  --namespace cert-manager \
  --cert="$CA_CRT" \
  --key="$CA_KEY" \
  --dry-run=client -o yaml | kubectl apply -f -

# 2. ClusterIssuer (na cert-manager — CRDs moeten ready zijn)
log "Apply uwv-platform ClusterIssuer (host-managed CA)"
# Wacht expliciet tot de CRD bestaat (cert-manager helm --wait dekt dit, maar zekerheid)
kubectl wait --for=condition=Established crd/clusterissuers.cert-manager.io --timeout=2m
kubectl apply -f "${ROOT}/infrastructure/helm/cert-manager/cluster-issuer.yaml"

# 2a. Re-issue leaf-certs als de CA is veranderd. cert-manager regenereert
# elk Secret automatisch zodra het verdwijnt, getekend door de huidige CA.
if [[ "$CA_CHANGED" == "yes" ]]; then
  log "Re-issue leaf-certs door uwv-platform-issuer"
  kubectl get certificates -A \
    -o jsonpath='{range .items[?(@.spec.issuerRef.name=="uwv-platform-issuer")]}{.metadata.namespace}{" "}{.spec.secretName}{"\n"}{end}' \
    | while read -r ns secret; do
        [[ -z "$ns" || -z "$secret" ]] && continue
        kubectl -n "$ns" delete secret "$secret" --ignore-not-found=true >/dev/null 2>&1 || true
      done
fi

# 3. ingress-nginx
log "Install ingress-nginx ${INGRESS_NGINX_VERSION}"
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
  --namespace ingress-nginx --create-namespace \
  --version "${INGRESS_NGINX_VERSION}" \
  $(chart_value_args ingress-nginx) \
  --wait --timeout 5m

# 3a. Extra port 8443 op de ingress-nginx-controller Service.
# Browsers gebruiken `*.uwv-platform.local:8443` (k3d port-mapt host:8443
# → node:443). Maar server-to-server-calls *binnen* de cluster zien geen
# host-mapping — die hebben dezelfde URL nodig om dezelfde plek te bereiken.
# Zonder deze patch faalt bv. OpenMetadata's OIDC-discovery naar Keycloak
# met "Connection refused" op poort 8443.
# Idempotent: alleen toevoegen als 8443 nog niet in de Service-spec staat.
log "Patch ingress-nginx-controller Service: voeg poort 8443 toe (in-cluster bereikbaarheid)"
if ! kubectl get svc -n ingress-nginx ingress-nginx-controller \
     -o jsonpath='{.spec.ports[?(@.port==8443)].port}' 2>/dev/null | grep -q 8443; then
  kubectl patch svc -n ingress-nginx ingress-nginx-controller --type=json \
    -p='[{"op":"add","path":"/spec/ports/-","value":{"name":"https-8443","port":8443,"protocol":"TCP","targetPort":"https","appProtocol":"https"}}]' \
    >/dev/null
fi

# 3b. CoreDNS-override voor *.${PLATFORM_DOMAIN}.
# Zonder deze override resolved een pod `keycloak.uwv-platform.local` via de
# upstream DNS van de host (de Mac's /etc/hosts), die alles naar 127.0.0.1
# mapped. Server-side OIDC-calls vanuit pods knallen dan op localhost en
# falen met "Connection refused".
# Fix: een CoreDNS server-block dat wildcard-matched naar de ingress-nginx
# Service-ClusterIP. k3s mounts coredns-custom automatisch onder
# /etc/coredns/custom/ en het Corefile importeert *.server-files als
# extra server-blocks. ClusterIP wordt dynamisch ingelezen (kan per
# bootstrap variëren, k3d alloceert uit 10.43.0.0/16).
#
# Twee template-blocks:
#   - IN A: levert ClusterIP-record voor *.${PLATFORM_DOMAIN}
#   - IN AAAA: rcode NOERROR (lege answer-set). Zonder dit krijgt een AAAA-
#     query SERVFAIL — template matched alleen IN A en de fallthrough vindt
#     geen volgende plugin in dit server-block. Go's net.Resolver doet
#     parallel A+AAAA en faalt op SERVFAIL met "lookup ... Try again";
#     dat brak de Grafana OIDC token-exchange naar
#     keycloak.${PLATFORM_DOMAIN}. NSS/getent is tolerant en geeft de A
#     terug, dus handmatige tests met `getent hosts` lieten dit niet zien.
#     NOERROR is de juiste DNS-respons voor "host bestaat, geen AAAA".
if [[ "${IS_LOCAL:-yes}" == "yes" ]]; then
  log "Apply CoreDNS-override voor *.${PLATFORM_DOMAIN} → ingress-nginx ClusterIP"
  INGRESS_CLUSTERIP="$(kubectl get svc -n ingress-nginx ingress-nginx-controller \
    -o jsonpath='{.spec.clusterIP}')"
  DOMAIN_ESCAPED="$(echo "${PLATFORM_DOMAIN}" | sed 's/\./\\\\./g')"
  kubectl apply -f - <<EOF >/dev/null
apiVersion: v1
kind: ConfigMap
metadata:
  name: coredns-custom
  namespace: kube-system
data:
  uwv.server: |
    ${PLATFORM_DOMAIN}:53 {
        errors
        cache 30
        template IN A ${PLATFORM_DOMAIN} {
            match ^([a-zA-Z0-9-]+\.)?${DOMAIN_ESCAPED}\.\$
            answer "{{ .Name }} 60 IN A ${INGRESS_CLUSTERIP}"
            fallthrough
        }
        template IN AAAA ${PLATFORM_DOMAIN} {
            match ^([a-zA-Z0-9-]+\.)?${DOMAIN_ESCAPED}\.\$
            rcode NOERROR
            fallthrough
        }
    }
EOF
  kubectl rollout restart -n kube-system deploy/coredns >/dev/null
  kubectl rollout status -n kube-system deploy/coredns --timeout=60s >/dev/null
fi

# 4. PostgreSQL (shared)
log "Install PostgreSQL ${POSTGRES_VERSION} (gedeeld)"
kubectl create namespace uwv-data --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install postgres bitnami/postgresql \
  --namespace uwv-data \
  --version "${POSTGRES_VERSION}" \
  $(chart_value_args postgresql) \
  --atomic --wait --timeout 10m

# 4b. Object-store TLS-secret voorbereiden (vóór helm install).
#
# Mode-conditional: in k3d gebruiken we SeaweedFS, in aks/stackit MinIO.
# Zie ADR-0011 voor motivatie (MinIO repo gearchiveerd op GitHub) en
# infrastructure/helm/seaweedfs/values.yaml voor de chart-config.
#
# Beide paden produceren:
#   - in-cluster TLS cert voor de S3-endpoint (cert-manager Certificate)
#   - Secret `minio-ca-bundle` met label secrets.stackable.tech/class=minio-ca
#     (Stackable consumers leven via deze SecretClass — onveranderd per mode).
log "Prepare object-store TLS secret via cert-manager (mode=${DEPLOYMENT_MODE})"
kubectl create namespace uwv-platform --dry-run=client -o yaml | kubectl apply -f - >/dev/null

if [[ "${IS_LOCAL}" == "yes" ]]; then
  # ===== SeaweedFS branch (k3d) =====
  cat <<EOF | kubectl apply -f -
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: seaweedfs-s3-tls-internal
  namespace: uwv-platform
spec:
  secretName: seaweedfs-s3-tls-internal
  issuerRef:
    name: uwv-platform-issuer
    kind: ClusterIssuer
  commonName: seaweedfs-s3.uwv-platform.svc.cluster.local
  dnsNames:
    - seaweedfs-s3.uwv-platform.svc.cluster.local
    - seaweedfs-s3.uwv-platform.svc
    - seaweedfs-s3
    - s3.${PLATFORM_DOMAIN}
  duration: 8760h
EOF
  # Wacht tot het cert-manager-Secret bestaat. De seaweedfs chart leest
  # tls.crt + tls.key uit dit Secret rechtstreeks (geen re-key nodig).
  for i in {1..30}; do
    kubectl -n uwv-platform get secret seaweedfs-s3-tls-internal >/dev/null 2>&1 && break
    sleep 2
  done

  # CA-bundle voor Stackable S3Connection (Trino + Spark server-verify).
  # SecretClass-naam blijft `minio-ca` (zie platform/03-storage/secretclass-minio-ca.yaml)
  # zodat de k3d-overlay op s3connection-minio.yaml alleen `host:` + `port:`
  # hoeft te patchen. Inhoud per mode anders (SeaweedFS CA in k3d, MinIO CA
  # in aks/stackit) — Stackable consumers zien geen verschil.
  TMPCA=$(mktemp); TMPCRT=$(mktemp); TMPKEY=$(mktemp)
  kubectl -n uwv-platform get secret seaweedfs-s3-tls-internal -o jsonpath='{.data.ca\.crt}'  | base64 -d > "$TMPCA"
  kubectl -n uwv-platform get secret seaweedfs-s3-tls-internal -o jsonpath='{.data.tls\.crt}' | base64 -d > "$TMPCRT"
  kubectl -n uwv-platform get secret seaweedfs-s3-tls-internal -o jsonpath='{.data.tls\.key}' | base64 -d > "$TMPKEY"
  kubectl -n uwv-platform create secret generic minio-ca-bundle \
    --from-file=ca.crt="$TMPCA" \
    --from-file=tls.crt="$TMPCRT" \
    --from-file=tls.key="$TMPKEY" \
    --dry-run=client -o yaml | \
    sed 's|^metadata:|metadata:\n  labels:\n    secrets.stackable.tech/class: minio-ca|' | \
    kubectl apply -f -

  # SeaweedFS S3 identity-config. Format: JSON met `identities[].credentials[]`.
  # We hergebruiken accessKey/secretKey uit `minio-s3-credentials` (zie
  # platform/01-secrets/dev-secrets.yaml) zodat alle bestaande Stackable
  # S3Connection-consumers onveranderd blijven werken.
  log "Render seaweedfs-s3-config Secret from minio-s3-credentials"
  # dev-secrets.yaml is nog niet toegepast op dit punt (gebeurt pas later in
  # deze script), dus lees credentials uit het yaml-bestand zelf — niet uit
  # de cluster.
  S3_AK="$(awk '/^  accessKey:/ {gsub(/"/,""); print $2; exit}' "${ROOT}/platform/01-secrets/dev-secrets.yaml")"
  S3_SK="$(awk '/^  secretKey:/ {gsub(/"/,""); print $2; exit}' "${ROOT}/platform/01-secrets/dev-secrets.yaml")"
  if [[ -z "$S3_AK" || -z "$S3_SK" ]]; then
    error "Kon accessKey/secretKey niet lezen uit dev-secrets.yaml — controleer minio-s3-credentials block."
  fi
  TMPS3=$(mktemp)
  cat > "$TMPS3" <<EOF
{
  "identities": [
    {
      "name": "admin",
      "credentials": [
        { "accessKey": "${S3_AK}", "secretKey": "${S3_SK}" }
      ],
      "actions": ["Admin", "Read", "Write", "List", "Tagging"]
    }
  ]
}
EOF
  kubectl -n uwv-platform create secret generic seaweedfs-s3-config \
    --from-file=seaweedfs_s3_config="$TMPS3" \
    --dry-run=client -o yaml | kubectl apply -f -
  rm -f "$TMPS3"
  # $TMPCA / $TMPCRT / $TMPKEY blijven staan — de uwv-ca-bundle stap
  # hieronder leest $TMPCA en het gemeenschappelijke `rm -f` aan het einde
  # ruimt op. (Onveranderd t.o.v. MinIO-branch.)

else
  # ===== MinIO branch (aks/stackit) — onveranderd =====
  cat <<EOF | kubectl apply -f -
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: minio-tls-internal
  namespace: uwv-platform
spec:
  secretName: minio-tls-internal
  issuerRef:
    name: uwv-platform-issuer
    kind: ClusterIssuer
  commonName: minio.uwv-platform.svc.cluster.local
  dnsNames:
    - minio.uwv-platform.svc.cluster.local
    - minio.uwv-platform.svc
    - minio
    - minio.${PLATFORM_DOMAIN}
  duration: 8760h
EOF
  # Wacht tot Secret bestaat
  for i in {1..30}; do
    kubectl -n uwv-platform get secret minio-tls-internal >/dev/null 2>&1 && break
    sleep 2
  done
  # Re-key naar de naam + sleutels die MinIO chart verwacht
  TMPCRT=$(mktemp); TMPKEY=$(mktemp); TMPCA=$(mktemp)
  kubectl -n uwv-platform get secret minio-tls-internal -o jsonpath='{.data.tls\.crt}' | base64 -d > "$TMPCRT"
  kubectl -n uwv-platform get secret minio-tls-internal -o jsonpath='{.data.tls\.key}' | base64 -d > "$TMPKEY"
  kubectl -n uwv-platform get secret minio-tls-internal -o jsonpath='{.data.ca\.crt}' | base64 -d > "$TMPCA"
  kubectl -n uwv-platform create secret generic minio-tls-internal-fixed \
    --from-file=public.crt="$TMPCRT" --from-file=private.key="$TMPKEY" --from-file=ca.crt="$TMPCA" \
    --dry-run=client -o yaml | kubectl apply -f -
  # CA-bundle voor S3Connection (Stackable Trino + Spark server-verify).
  # tls.crt + tls.key zijn ook nodig: Stackable secret-operator levert deze
  # in format `tls-pkcs12` (Spark eist PKCS12-truststore), wat een complete
  # keypair in de bron-secret vereist — anders faalt PVC-mount op
  # 'missing required file tls.crt'.
  kubectl -n uwv-platform create secret generic minio-ca-bundle \
    --from-file=ca.crt="$TMPCA" \
    --from-file=tls.crt="$TMPCRT" \
    --from-file=tls.key="$TMPKEY" \
    --dry-run=client -o yaml | \
    sed 's|^metadata:|metadata:\n  labels:\n    secrets.stackable.tech/class: minio-ca|' | \
    kubectl apply -f -
fi
# uwv-ca-bundle: initial bundle = UWV self-signed CA + public roots (Mozilla
# bundle from curl.se/cacert.pem). Public roots are required so workloads
# that point REQUESTS_CA_BUNDLE/SSL_CERT_FILE at /etc/uwv-ca/ca.crt (Airflow,
# Superset) can verify Let's Encrypt-issued certs on
# {keycloak,airflow,...}.eu-sovereigndataplatform.com. Without this, Airflow's
# OIDC token exchange fails with 'unable to get local issuer certificate'.
# Stackable secret-operator's CA gets appended further down this script.
#
# We use delete+create (not `apply`) because the bundle exceeds 256KB once
# concatenated; `apply` records the whole resource as a metadata annotation
# (limit 256 KB) and rejects it. Delete+create avoids that path.
TMPPUB=$(mktemp)
log "Fetching Mozilla CA bundle (public roots) for uwv-ca-bundle"
curl -fsSL https://curl.se/ca/cacert.pem -o "$TMPPUB"
TMPCOMBINED=$(mktemp)
cat "$TMPPUB" "$TMPCA" > "$TMPCOMBINED"
kubectl -n uwv-platform delete configmap uwv-ca-bundle --ignore-not-found >/dev/null
kubectl -n uwv-platform create configmap uwv-ca-bundle \
  --from-file=ca.crt="$TMPCOMBINED" >/dev/null
rm -f "$TMPCRT" "$TMPKEY" "$TMPCA" "$TMPPUB" "$TMPCOMBINED"

# 5. Object-store install — SeaweedFS (k3d) of MinIO (aks/stackit).
kubectl create namespace uwv-platform --dry-run=client -o yaml | kubectl apply -f -
if [[ "${IS_LOCAL}" == "yes" ]]; then
  log "Install SeaweedFS ${SEAWEEDFS_VERSION}"
  helm upgrade --install seaweedfs seaweedfs/seaweedfs \
    --namespace uwv-platform \
    --version "${SEAWEEDFS_VERSION}" \
    $(chart_value_args seaweedfs) \
    --wait --timeout 10m
  # NB: niet --atomic. SeaweedFS chart's post-install bucket-hook draait pas
  # NÁ de Helm-release "Succeeded"-state. --atomic zou bij rollback de hook
  # killen voor bucket-creatie. Zonder --atomic: bij failure handmatige
  # `helm uninstall seaweedfs` nodig — acceptabel voor k3d dev.
  S3_ENDPOINT_URL="https://seaweedfs-s3.uwv-platform.svc.cluster.local:8443"
else
  log "Install MinIO ${MINIO_VERSION}"
  helm upgrade --install minio minio/minio \
    --namespace uwv-platform \
    --version "${MINIO_VERSION}" \
    $(chart_value_args minio) \
    --atomic --wait --timeout 10m
  S3_ENDPOINT_URL="https://minio.uwv-platform.svc.cluster.local:9000"
fi

# 5a. Mode-agnostic S3-endpoint ConfigMap. Consumed by spark-events-prefix-init
# Job en (future) andere mode-onafhankelijke Jobs die direct tegen de S3-API
# praten. Stackable consumers (Hive/Trino/Spark/etc.) lezen NIET hieruit —
# die gaan via de S3Connection CR.
log "Apply s3-endpoint-config ConfigMap (${S3_ENDPOINT_URL})"
kubectl -n uwv-platform create configmap s3-endpoint-config \
  --from-literal=endpoint="${S3_ENDPOINT_URL}" \
  --dry-run=client -o yaml | kubectl apply -f -

# 6. Prometheus + Grafana — moet vóór Keycloak, want Keycloak's chart
# enabled=true op metrics.serviceMonitor referenceert de
# monitoring.coreos.com/v1 CRDs uit deze stack.
log "Install kube-prometheus-stack ${PROM_VERSION}"
kubectl create namespace uwv-monitoring --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install prometheus prometheus-community/kube-prometheus-stack \
  --namespace uwv-monitoring \
  --version "${PROM_VERSION}" \
  $(chart_value_args prometheus-stack) \
  --atomic --wait --timeout 15m

# 6b. Postgres reconciliation — MUST land before Keycloak install.
# Op cloud-modes (aks/stackit) is de in-line `initdb.scripts.00-uwv-databases.sql`
# uit values-{aks,stackit}.yaml genulld (Bitnami chart faalt stil bij eerste
# init op fresh cloud PVCs — zie values-aks.yaml). Het uwvplatform-role +
# de databases worden daardoor pas later aangemaakt door
# infrastructure/azure/postgres-create-databases.yaml. Maar Keycloak's chart
# verbindt direct na install met `uwvplatform@postgres`; als die user nog niet
# bestaat → StatefulSet crashloopt → helm --atomic rolt terug → bootstrap dood.
# Idempotent: ALTER USER + IF NOT EXISTS checks. Skip op k3d (local-path
# storage initdb werkt daar wel).
if [[ "${IS_CLOUD:-no}" == "yes" ]]; then
  log "Wait for postgres pod Ready (cloud-mode pre-Keycloak reconcile)"
  kubectl -n uwv-data wait --for=condition=Ready pod -l app.kubernetes.io/name=postgresql --timeout=5m

  log "Reconcile postgres superuser password + uwvplatform role (idempotent)"
  PG_PW=$(kubectl -n uwv-data get secret postgres-postgresql -o jsonpath='{.data.postgres-password}' | base64 -d)
  kubectl -n uwv-data exec postgres-postgresql-0 -- env PGPASSWORD="${PG_PW}" \
    psql -U postgres -c "ALTER USER postgres WITH PASSWORD '${PG_PW}';" >/dev/null
  kubectl -n uwv-data exec postgres-postgresql-0 -- env PGPASSWORD="${PG_PW}" bash -c \
    "psql -U postgres -tAc \"SELECT 1 FROM pg_roles WHERE rolname='uwvplatform'\" | grep -q 1 || \
     psql -U postgres -c \"CREATE USER uwvplatform WITH PASSWORD '${PG_PW}' CREATEDB;\""

  log "Apply postgres-create-databases Job (creates keycloak/superset/airflow/openmetadata/platform DBs)"
  kubectl apply -f "$ROOT/infrastructure/azure/postgres-create-databases.yaml"
  kubectl -n uwv-data wait --for=condition=Complete job/postgres-create-databases --timeout=2m \
    || warn "postgres-create-databases Job did not complete; check 'kubectl -n uwv-data logs job/postgres-create-databases'"
fi

# 7. Keycloak — eerst realm-ConfigMap, daarna chart die hem mountt
log "ConfigMap: Keycloak UWV-realm"
kubectl create namespace uwv-auth --dry-run=client -o yaml | kubectl apply -f -
kubectl create configmap keycloak-uwv-realm \
  --namespace uwv-auth \
  --from-file=uwv-realm.json="${ROOT}/infrastructure/helm/keycloak/realm-uwv.json" \
  --dry-run=client -o yaml | kubectl apply -f -

log "Install Keycloak ${KEYCLOAK_VERSION}"
helm upgrade --install keycloak bitnami/keycloak \
  --namespace uwv-auth \
  --version "${KEYCLOAK_VERSION}" \
  $(chart_value_args keycloak) \
  --atomic --wait --timeout 10m

# 8. Stackable operators
# Stackablectl 1.4+ heeft de `operator install --release-file` syntax laten
# vallen; we gebruiken nu de built-in 26.11 release. Custom pinning kan later
# via 'release install <name> -r <file>' (zie release.yaml).
log "Install Stackable operators (release 26.11)"
stackablectl release install 26.11 --operator-namespace stackable-operators

log "Wachten tot Stackable operator-pods aanwezig zijn (stackablectl returns before pods are scheduled)"
for i in {1..60}; do
  count=$(kubectl -n stackable-operators get pods --no-headers 2>/dev/null | wc -l)
  if [[ "$count" -gt 0 ]]; then break; fi
  sleep 2
done

log "Wachten tot Stackable operator-pods Ready zijn (timeout 5m)"
kubectl wait --for=condition=Ready pod -n stackable-operators \
  -l stackable.tech/vendor=Stackable \
  --timeout=5m || warn "Niet alle Stackable operator-pods zijn (nog) Ready — check 'kubectl get pods -A'"

# Stackable's "release 26.3" installs every operator (~18 deployments). On a
# single-node D8s_v6 with AKS default max-pods=60 that pushes us against the
# pod limit, blocking OpenSearch Dashboards from scheduling. We don't use
# Druid / HBase / HDFS / the Stackable opensearch operator (we install
# OpenSearch via the official Helm chart), so uninstall those 4 to free 4
# pod slots. Idempotent — safe to re-run.
log "Removing unused Stackable operators (druid, hbase, hdfs, opensearch) to stay under pod limit"
for op in druid-operator hbase-operator hdfs-operator opensearch-operator; do
  if helm -n stackable-operators status "$op" >/dev/null 2>&1; then
    helm -n stackable-operators uninstall "$op" >/dev/null 2>&1 || warn "Kon $op niet verwijderen"
  fi
done

# uwv-ca-bundle uitbreiden met de Stackable secret-operator self-signed CA.
# Stackable Trino/Hive/Kafka/etc. krijgen pod-certs uit deze CA voor in-cluster
# TLS (tls-internal SecretClass). Zonder deze CA in de bundle weigeren clients
# als Superset (REQUESTS_CA_BUNDLE → /etc/uwv-ca/ca.crt) een SQLAlchemy-
# verbinding naar https://uwv-trino-coordinator:8443 met
# 'self-signed certificate in certificate chain'. De originele uwv-platform-
# issuer CA blijft staan voor extern verkeer (Keycloak via :8443 ingress).
#
# secret-provisioner-tls-ca wordt door secret-operator pas gegenereerd op
# eerste cert-request via de `tls` SecretClass. Forceer dat met een
# kortlevende Pod die zo'n volume mountt.
log "Trigger secret-provisioner-tls-ca generation via dummy CSI volume Pod"
kubectl -n stackable-operators delete pod tls-ca-trigger --ignore-not-found --wait=true >/dev/null 2>&1 || true
# secret-operator >= v26.3 only accepts CSI Persistent mode (not the older
# Ephemeral inline `csi:` volume). Use Kubernetes generic ephemeral volumes —
# a PVC is generated on demand and bound to the Pod's lifecycle, but the
# CSI sees it as a Persistent volume so secrets.stackable.tech is happy.
cat <<'EOF' | kubectl apply -f - >/dev/null
apiVersion: v1
kind: Pod
metadata:
  name: tls-ca-trigger
  namespace: stackable-operators
spec:
  restartPolicy: Never
  terminationGracePeriodSeconds: 1
  containers:
  - name: idle
    image: registry.k8s.io/pause:3.9
    volumeMounts:
    - name: tls
      mountPath: /tls
  volumes:
  - name: tls
    ephemeral:
      volumeClaimTemplate:
        metadata:
          annotations:
            secrets.stackable.tech/class: tls
            secrets.stackable.tech/scope: pod
        spec:
          accessModes: [ReadWriteOnce]
          storageClassName: secrets.stackable.tech
          resources:
            requests:
              storage: 1Mi
EOF

log "Wachten tot secret-provisioner-tls-ca beschikbaar is (timeout 10m)"
SECRET_READY=false
for i in {1..300}; do
  if kubectl -n stackable-operators get secret secret-provisioner-tls-ca >/dev/null 2>&1; then
    SECRET_READY=true
    break
  fi
  sleep 2
done
kubectl -n stackable-operators delete pod tls-ca-trigger --ignore-not-found --wait=false >/dev/null 2>&1 || true

# Hard-fail als de CA niet beschikbaar is: zonder Stackable-CA in uwv-ca-bundle
# weigert Superset (en andere clients met REQUESTS_CA_BUNDLE=/etc/uwv-ca/ca.crt)
# elke TLS-verbinding naar Trino/Hive/Kafka met 'self-signed certificate in
# certificate chain'. Stille soft-fail leidde voorheen tot moeilijk te
# debuggen 500-errors in superset-init bij DB-registratie.
if [[ "$SECRET_READY" != "true" ]]; then
  error "secret-provisioner-tls-ca niet verschenen binnen 10m — secret-operator-pod waarschijnlijk niet healthy. Check 'kubectl -n stackable-operators get pods' en run bootstrap opnieuw."
fi

log "uwv-ca-bundle extenden met Stackable secret-operator CA"
TMPCA=$(mktemp)
TMPCAS=$(mktemp)
kubectl -n uwv-platform get cm uwv-ca-bundle -o jsonpath='{.data.ca\.crt}' > "$TMPCA"
kubectl -n stackable-operators get secret secret-provisioner-tls-ca \
  -o jsonpath='{.data.0\.ca\.crt}' | base64 -d > "$TMPCAS"
cat "$TMPCA" "$TMPCAS" > "$TMPCA.combined"
# delete+create (apply hits 256KB annotation limit — bundle now contains
# 150+ public roots + UWV CA + Stackable CA).
kubectl -n uwv-platform delete configmap uwv-ca-bundle --ignore-not-found >/dev/null
kubectl -n uwv-platform create configmap uwv-ca-bundle \
  --from-file=ca.crt="$TMPCA.combined" >/dev/null
rm -f "$TMPCA" "$TMPCAS" "$TMPCA.combined"

# Sanity-check: bundle moet "secret-operator self-signed" subject bevatten.
# Decode the PEM bundle to human-readable form first — the literal CN string
# only appears in the ASN.1 (binary) of each cert, never in the base64 text.
# Plain `grep "secret-operator self-signed"` on the raw bundle is broken even
# when the cert IS present.
TMPBUNDLE=$(mktemp)
kubectl -n uwv-platform get cm uwv-ca-bundle -o jsonpath='{.data.ca\.crt}' > "$TMPBUNDLE"
if ! openssl crl2pkcs7 -nocrl -certfile "$TMPBUNDLE" 2>/dev/null \
   | openssl pkcs7 -print_certs -noout 2>/dev/null \
   | grep -q "secret-operator self-signed"; then
  rm -f "$TMPBUNDLE"
  error "uwv-ca-bundle bevat na merge geen 'secret-operator self-signed' subject — CA-merge faalde stil."
fi
rm -f "$TMPBUNDLE"

# 9. OpenSearch single-node voor Vector logs, Grafana en OpenSearch Dashboards
log "Install OpenSearch ${OPENSEARCH_VERSION} (single-node, uwv-meta)"
kubectl create namespace uwv-meta --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install opensearch-uwv opensearch/opensearch \
  --namespace uwv-meta \
  --version "${OPENSEARCH_VERSION}" \
  $(chart_value_args opensearch) \
  --atomic --wait --timeout 10m

# 9b. OpenSearch 3.x voor OpenMetadata. OM 2.1 eist OpenSearch >= 3.4; de
# log-OpenSearch hierboven blijft 2.x. Alles hierin is opnieuw op te bouwen
# uit de OM-database (reindex), dus er staat geen eigen data in.
log "Install OpenSearch for OpenMetadata (chart ${OPENSEARCH_OM_VERSION}, uwv-meta)"
helm upgrade --install opensearch-om opensearch/opensearch \
  --namespace uwv-meta \
  --version "${OPENSEARCH_OM_VERSION}" \
  $(chart_value_args opensearch-om) \
  --atomic --wait --timeout 10m

# 9a. OpenSearch Dashboards — UI voor logs (uwv-logs-*) en OM-search indices.
log "Install OpenSearch Dashboards ${OPENSEARCH_DASHBOARDS_VERSION} (uwv-meta)"
helm upgrade --install opensearch-dashboards-uwv opensearch/opensearch-dashboards \
  --namespace uwv-meta \
  --version "${OPENSEARCH_DASHBOARDS_VERSION}" \
  $(chart_value_args opensearch-dashboards) \
  --atomic --wait --timeout 10m

# 10. OpenMetadata
# Voor de OIDC-koppeling met Keycloak doet de OM-pod server-side een
# token-exchange tegen https://keycloak.uwv-platform.local:8443 (zelf-signed
# CA via uwv-platform-issuer). De pod's Java truststore krijgt die CA via
# een initContainer; daarvoor moet de uwv-ca-bundle ConfigMap óók in de
# uwv-meta namespace bestaan.
log "uwv-ca-bundle ConfigMap kopiëren naar uwv-meta (voor OM Java truststore)"
# delete+create — bundle is >256KB so `apply` rejects it (annotation limit).
TMPCAYAML=$(mktemp)
kubectl -n uwv-platform get configmap uwv-ca-bundle -o jsonpath='{.data.ca\.crt}' > "$TMPCAYAML"
kubectl -n uwv-meta delete configmap uwv-ca-bundle --ignore-not-found >/dev/null
kubectl -n uwv-meta create configmap uwv-ca-bundle --from-file=ca.crt="$TMPCAYAML" >/dev/null
rm -f "$TMPCAYAML"

# OpenMetadata helm-chart hardcodes db-credential secret naam `mysql-secrets`
# met key `openmetadata-mysql-password`, ook bij Postgres. Aanmaken vóór
# install zodat het Deployment niet faalt op missing secret-key.
log "OpenMetadata mysql-secrets (chart-quirk, ook voor Postgres-deploy)"
PG_PW=$(kubectl -n uwv-data get secret postgres-postgresql -o jsonpath='{.data.password}' | base64 -d)
kubectl -n uwv-meta create secret generic mysql-secrets \
  --from-literal=openmetadata-mysql-password="${PG_PW}" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

# OpenMetadata Helm chart referencet `openmetadata-oidc-client` Secret in
# uwv-meta (Keycloak SSO). Die zit in platform/01-secrets/dev-secrets.yaml en
# wordt normaal door deploy-platform aangemaakt — maar dat draait NÁ bootstrap.
# Pas alle dev-secrets nu vast toe; idempotent en deploy-platform re-applyt ze
# straks gewoon.
log "Apply platform/01-secrets/dev-secrets.yaml (vereist door OM-helm-chart)"
kubectl apply -f "${ROOT}/platform/01-secrets/dev-secrets.yaml" >/dev/null

log "Install OpenMetadata ${OPENMETADATA_VERSION}"
helm upgrade --install openmetadata open-metadata/openmetadata \
  --namespace uwv-meta \
  --version "${OPENMETADATA_VERSION}" \
  $(chart_value_args openmetadata) \
  --wait --timeout 15m || warn "OpenMetadata install timing out — continue (init-Job kan later draaien)"

# Sommige OM-chart versies negeren `openmetadata.config.authentication.*`
# vanuit values.yaml (template-pad heeft kleine variaties tussen 1.5.x
# patches). Defensieve helm upgrade --set forceert de publieke URLs zodat
# de Secret die OM gebruikt voor AUTHENTICATION_AUTHORITY / _CALLBACK_URL
# / _PUBLIC_KEYS zeker de juiste hostname bevat — alleen voor cloud-mode.
# Op k3d blijft `*.uwv-platform.local` staan; anders krijg je
# "Invalid parameter: redirect_uri" bij login (callback wijst dan naar
# cloud-domein terwijl de browser op .local zit en de Keycloak-client
# alleen *.uwv-platform.local accepteert).
if [[ "${IS_CLOUD}" == "yes" ]]; then
  log "Defensieve OM helm-upgrade — pin auth URLs op ${PLATFORM_DOMAIN}"
  helm upgrade --install openmetadata open-metadata/openmetadata \
    --namespace uwv-meta \
    --version "${OPENMETADATA_VERSION}" \
    --reuse-values \
    --set openmetadata.config.authentication.authority="https://keycloak.${PLATFORM_DOMAIN}/realms/uwv" \
    --set openmetadata.config.authentication.callbackUrl="https://openmetadata.${PLATFORM_DOMAIN}/callback" \
    --set "openmetadata.config.authentication.publicKeys[0]=https://openmetadata.${PLATFORM_DOMAIN}/api/v1/system/config/jwks" \
    --set "openmetadata.config.authentication.publicKeys[1]=https://keycloak.${PLATFORM_DOMAIN}/realms/uwv/protocol/openid-connect/certs" \
    --wait --timeout 5m >/dev/null 2>&1 || warn "OM auth-URL pin faalde (helm upgrade) — verifieer manually"
fi

# Chart-bug workaround: OIDC_CUSTOM_PARAMS wordt door templates/secrets.yaml
# als `{{ .customParams | quote | b64enc }}` gerenderd. De `quote`-filter
# wraps `{}` in dubbele quotes → in openmetadata.yaml staat dan
# `customParams: "{}"` (een string), terwijl Java's Jackson een Map verwacht.
# Patch de auth-secret zodat `OIDC_CUSTOM_PARAMS` letterlijk `{}` is, en
# herstart de pod zodat envFrom de nieuwe waarde leest.
log "Patch OIDC_CUSTOM_PARAMS (chart-quote-bug workaround) + restart pod"
PATCH_VAL=$(printf '{}' | base64)
kubectl -n uwv-meta patch secret openmetadata-authentication-secret \
  --type='json' \
  -p="[{\"op\":\"replace\",\"path\":\"/data/OIDC_CUSTOM_PARAMS\",\"value\":\"${PATCH_VAL}\"}]" \
  >/dev/null 2>&1 || warn "patch OIDC_CUSTOM_PARAMS faalde — check helm release"
kubectl -n uwv-meta delete pod -l app.kubernetes.io/name=openmetadata >/dev/null 2>&1 || true
kubectl -n uwv-meta rollout status deploy/openmetadata --timeout=10m >/dev/null \
  || warn "OpenMetadata pod niet ready binnen 10m — check 'kubectl -n uwv-meta logs ...'"

# Genereer een admin-JWT op basis van de ingestion-bot in OM's Postgres-DB.
# OM 1.5 met `provider=custom-oidc` heeft geen basic-auth, dus `users/login`
# werkt niet. De `ingestion-bot` user heeft een fernet-encrypted JWT in
# user_entity; we decrypten met de fernet-key uit de OM Secret en patchen
# zowel de uwv-meta `openmetadata-admin` Secret (init-Job) als een kopie
# in uwv-platform (governance_om_ingest DAG draait daar).
log "Genereer admin-JWT (decrypt ingestion-bot fernet-token) + sync naar uwv-platform"
# JWT-block fail-soft: als OM nog niet ready is bestaan secret/db niet → skip met warn.
JWT=""
set +e
FERNET=$(kubectl -n uwv-meta get secret openmetadata-fernetkey-secret -o jsonpath='{.data}' 2>/dev/null \
  | python3 -c 'import json,sys,base64;d=json.load(sys.stdin);print(next(iter(base64.b64decode(v).decode() for v in d.values())))' 2>/dev/null)
ENCRYPTED=$(kubectl -n uwv-data exec postgres-postgresql-0 -c postgresql -- \
  env PGPASSWORD="$(kubectl -n uwv-data get secret postgres-postgresql -o jsonpath='{.data.password}' | base64 -d)" \
  psql -U postgres -d openmetadata -t -A -c \
  "SELECT json->'authenticationMechanism'->'config'->>'JWTToken' FROM user_entity WHERE name='ingestion-bot' LIMIT 1;" \
  2>/dev/null | sed 's/^fernet://')
if [[ -n "${FERNET}" && -n "${ENCRYPTED}" ]]; then
  JWT=$(python3 -c "
from cryptography.fernet import MultiFernet, Fernet
mf = MultiFernet([Fernet(k.encode()) for k in '${FERNET}'.split(',')])
print(mf.decrypt(b'${ENCRYPTED}').decode())
" 2>/dev/null)
fi
set -e
if [[ -n "${JWT:-}" ]]; then
  JWT_B64=$(printf '%s' "$JWT" | base64 | tr -d '\n')
  kubectl -n uwv-meta patch secret openmetadata-admin --type='json' \
    -p="[{\"op\":\"replace\",\"path\":\"/data/jwtToken\",\"value\":\"${JWT_B64}\"}]" >/dev/null
  # Kopie naar uwv-platform — KPO-tasks (governance_om_ingest) draaien daar
  # en lezen `OM_JWT_TOKEN` via secretKeyRef.
  kubectl -n uwv-platform create secret generic openmetadata-admin \
    --from-literal=jwtToken="$JWT" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ok "admin-JWT geseed in uwv-meta + uwv-platform"
else
  warn "JWT-decrypt faalde — 'kubectl apply -k platform/13-openmetadata-config/' werkt nu niet"
fi

# Kopie van openmetadata-uwv-config ConfigMap naar uwv-platform — de DAG
# `governance_om_ingest` draait KPO-pods in uwv-platform en mountt deze
# ConfigMap op /config voor metadata-ingest workflows.
log "Kopieer openmetadata-uwv-config ConfigMap naar uwv-platform (voor om-ingest DAG)"
kubectl -n uwv-meta get configmap openmetadata-uwv-config -o yaml 2>/dev/null \
  | sed -e 's/namespace: uwv-meta/namespace: uwv-platform/' \
        -e '/resourceVersion:/d' -e '/uid:/d' -e '/creationTimestamp:/d' \
  | kubectl apply -f - >/dev/null \
  || warn "ConfigMap kopie faalde — pas eerst 'kubectl apply -k platform/13-openmetadata-config/' toe"

# Spiegel Keycloak admin-password naar uwv-meta zodat de keycloak-om-user-sync
# CronJob er bij kan (cross-NS Secret-mount kan niet in vanilla K8s). Bitnami
# chart stopt het wachtwoord in NS uwv-auth, secret `keycloak`, key
# `admin-password`. Wij maken `keycloak-admin-secret` in uwv-meta met dezelfde
# data — idempotent via apply.
log "Spiegel Keycloak admin-password naar uwv-meta (voor keycloak-om-user-sync CronJob)"
KC_ADMIN_PW=$(kubectl -n uwv-auth get secret keycloak -o jsonpath='{.data.admin-password}' 2>/dev/null | base64 -d)
if [[ -n "${KC_ADMIN_PW:-}" ]]; then
  kubectl -n uwv-meta create secret generic keycloak-admin-secret \
    --from-literal=admin-password="${KC_ADMIN_PW}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ok "keycloak-admin-secret aanwezig in uwv-meta"
else
  warn "Keycloak admin-password niet gevonden in uwv-auth — keycloak-om-user-sync CronJob zal falen tot dit secret bestaat"
fi

# Spiegel Postgres-root-password naar uwv-meta zodat:
#   - openmetadata-init's bot-promote-via-postgres-direct kan connecten
#   - openmetadata-jwt-rotate CronJob de encrypted JWT uit user_entity kan lezen
# Het PG-secret heet `postgres-postgresql` met key `password` in uwv-data
# (Bitnami chart default).
log "Spiegel Postgres-password naar uwv-meta (voor init-job + jwt-rotate CronJob)"
PG_PW=$(kubectl -n uwv-data get secret postgres-postgresql -o jsonpath='{.data.password}' 2>/dev/null | base64 -d)
if [[ -n "${PG_PW:-}" ]]; then
  kubectl -n uwv-meta create secret generic postgres-postgresql \
    --from-literal=password="${PG_PW}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  ok "postgres-postgresql aanwezig in uwv-meta"
else
  warn "Postgres-password niet gevonden in uwv-data — init-job kan ingestion-bot niet tot admin promoten"
fi

# 10b. oauth2-proxy voor de SeaweedFS Filer-UI (alleen k3d).
# Beschermt http://seaweedfs-filer:8888 met Keycloak-SSO via de
# `s3-browser` OIDC-client. Vereist dat het `s3-browser-oidc-client`
# Secret bestaat (apply step 10 doet `kubectl apply -f dev-secrets.yaml`).
if [[ "${IS_LOCAL}" == "yes" ]]; then
  log "Install oauth2-proxy ${OAUTH2_PROXY_VERSION} (s3-browser front voor SeaweedFS Filer UI)"
  helm upgrade --install s3-browser oauth2-proxy/oauth2-proxy \
    --namespace uwv-platform \
    --version "${OAUTH2_PROXY_VERSION}" \
    $(chart_value_args oauth2-proxy) \
    --wait --timeout 5m \
    || warn "oauth2-proxy install faalde — s3-browser UI niet bereikbaar; SeaweedFS S3-API zelf is wel up."
fi

# 11. Vector (logs collector → OpenSearch)
log "Install Vector ${VECTOR_VERSION} (Agent-mode op alle nodes)"
helm upgrade --install vector vector/vector \
  --namespace uwv-monitoring \
  --version "${VECTOR_VERSION}" \
  $(chart_value_args vector) \
  --wait --timeout 5m \
  || warn "Vector install faalde — log-aggregatie inactief, niet kritisch voor portal."

log "Bootstrap voltooid (mode=${DEPLOYMENT_MODE}, domain=${PLATFORM_DOMAIN})."
echo
if [[ "${IS_LOCAL}" == "yes" ]]; then
  echo "Endpoints (na /etc/hosts injectie + ingress-nginx ready):"
  port_suffix=":${PLATFORM_PORT}"
else
  echo "Endpoints (na public DNS propagation + LoadBalancer ready):"
  port_suffix=""
fi
echo "  https://keycloak.${PLATFORM_DOMAIN}${port_suffix}      (kcadmin / dev-only-pw)"
if [[ "${IS_LOCAL}" == "yes" ]]; then
  echo "  https://s3.${PLATFORM_DOMAIN}${port_suffix}          (SeaweedFS S3 API; SigV4 met uwvadmin/dev-pw)"
  echo "  https://s3-browser.${PLATFORM_DOMAIN}${port_suffix}  (filer-UI via oauth2-proxy/Keycloak)"
else
  echo "  https://minio-console.${PLATFORM_DOMAIN}${port_suffix} (uwvadmin / dev-only-pw)"
fi
echo "  https://grafana.${PLATFORM_DOMAIN}${port_suffix}       (admin / dev-only-pw)"
echo "  https://openmetadata.${PLATFORM_DOMAIN}${port_suffix}  (admin / dev-only-pw)"
echo
echo "Genereer een OpenMetadata JWT-token (voor init-Job + Airflow DAGs):"
echo "  kubectl -n uwv-meta exec deploy/openmetadata -- metadata generate-token > /tmp/om-token"
echo "  kubectl -n uwv-meta patch secret openmetadata-admin --type merge \\"
echo "    -p \"{\\\"stringData\\\":{\\\"jwtToken\\\":\\\"\$(cat /tmp/om-token)\\\"}}\""
echo
echo "Volgende stap: make deploy-platform MODE=${DEPLOYMENT_MODE}"
