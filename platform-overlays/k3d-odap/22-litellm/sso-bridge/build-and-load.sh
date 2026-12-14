#!/usr/bin/env bash
# Build the nao SSO bridge image and import it into the k3d cluster.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE_TAG="${IMAGE_TAG:-odap/litellm-sso-bridge:dev}"
CLUSTER_NAME="${CLUSTER_NAME:-odap-platform}"
docker build -t "${IMAGE_TAG}" "${DIR}/app"
k3d image import "${IMAGE_TAG}" -c "${CLUSTER_NAME}"
echo "Imported ${IMAGE_TAG}. Restart with: kubectl -n odap-platform rollout restart deploy/litellm-sso-bridge"
