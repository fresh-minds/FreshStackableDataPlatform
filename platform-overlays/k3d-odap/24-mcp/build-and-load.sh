#!/usr/bin/env bash
# Build the platform MCP server image and load it into the k3d cluster.
#   ./build-and-load.sh            -> odap/platform-mcp:<date-time>
#   TAG=odap/platform-mcp:x ./build-and-load.sh
# Then set the tag in deployment.yaml and `kubectl apply -k .`
set -euo pipefail
cd "$(dirname "$0")/server"
TAG="${TAG:-odap/platform-mcp:$(date +%Y%m%d-%H%M)}"
docker build -t "$TAG" .
k3d image import -c "${K3D_CLUSTER:-odap-platform}" "$TAG"
echo "$TAG"
