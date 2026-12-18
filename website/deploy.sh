#!/usr/bin/env bash
# Build the marketing site and install it on the edge server (Azure relay VM,
# Caddy) at /srv/eusdp-site. Caddy serves it for eu-sovereigndataplatform.com
# (site block in edge/Caddyfile.site; the live Caddy config is on the VM in
# /etc/caddy/Caddyfile.odap). Needs the relay admin SSH key.
#
#   ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"
HOST=relayadmin@20.229.75.146
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10
          -o UserKnownHostsFile="$HOME/.ssh/odap-relay-known-hosts" -i "$HOME/.ssh/odap-relay-admin")

python3 build.py
rsync -az --delete -e "ssh ${SSH_OPTS[*]}" dist/ "$HOST:/tmp/eusdp-site-new/"
ssh "${SSH_OPTS[@]}" "$HOST" 'sudo mkdir -p /srv/eusdp-site &&
  sudo rsync -a --delete --chown=root:root --chmod=D755,F644 /tmp/eusdp-site-new/ /srv/eusdp-site/ &&
  rm -rf /tmp/eusdp-site-new && echo "installed $(sudo find /srv/eusdp-site -type f | wc -l) files"'
