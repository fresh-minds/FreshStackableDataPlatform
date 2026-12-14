#!/usr/bin/env bash
# Pin CoreDNS's upstream resolvers for the live k3d-odap-platform cluster.
#
# Why: CoreDNS's Corefile forwards to /etc/resolv.conf, which the pod copies
# from the node when it starts. When this machine moves networks the node's
# resolver changes, but CoreDNS keeps the old one, so every external lookup
# returns SERVFAIL. On 2026-12 that broke pip installs and crash-looped
# Airflow and dbt docs for days.
#
# What: replace `forward . /etc/resolv.conf` with fixed public resolvers
# (Quad9 first, Cloudflare as a fallback), then drop k3s's
# `coredns.yaml.skip` marker so a k3s restart does not re-apply its bundled
# manifest over this edit. Trade-off: k3s no longer upgrades CoreDNS on its
# own; delete the .skip file (and re-run this script) after a k3s upgrade.
#
# Cluster-internal names, *.odap.local and *.eu-sovereigndataplatform.com are
# unaffected: they are answered by the kubernetes plugin and coredns-custom.
# Idempotent. Usage: platform-overlays/k3d-odap/coredns/pin-upstreams.sh
set -euo pipefail

UPSTREAMS="${UPSTREAMS:-9.9.9.9 149.112.112.112 1.1.1.1}"
SERVER_NODE="${SERVER_NODE:-k3d-odap-platform-server-0}"

for ip in $UPSTREAMS; do
  [[ "$ip" =~ ^[0-9.]+$ ]] || { echo "bad upstream: $ip" >&2; exit 1; }
done

corefile="$(kubectl -n kube-system get cm coredns -o jsonpath='{.data.Corefile}')"
new="$(printf '%s\n' "$corefile" | sed -E "s#^([[:space:]]*)forward \. .*#\1forward . ${UPSTREAMS}#")"
if ! grep -q "forward . ${UPSTREAMS}\$" <<<"$new"; then
  echo "could not find the forward line in the Corefile" >&2; exit 1
fi

if [[ "$new" != "$corefile" ]]; then
  # Patch only the Corefile key: k3s keeps NodeHosts up to date itself.
  kubectl -n kube-system patch cm coredns --type merge \
    -p "$(jq -n --arg c "$new" '{data: {Corefile: $c}}')" >/dev/null
  echo "Corefile: forward . ${UPSTREAMS}"
else
  echo "Corefile already pinned"
fi

docker exec "$SERVER_NODE" touch /var/lib/rancher/k3s/server/manifests/coredns.yaml.skip
echo "k3s will no longer re-apply its coredns manifest (coredns.yaml.skip)"

# The reload plugin picks the change up within ~30s; a restart makes it immediate.
kubectl -n kube-system rollout restart deploy/coredns >/dev/null
kubectl -n kube-system rollout status deploy/coredns --timeout=120s
