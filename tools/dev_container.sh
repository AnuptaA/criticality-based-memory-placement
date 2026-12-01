#!/usr/bin/env bash
# Local development only (macOS + Colima/Docker): create or reuse the
# Ubuntu 22.04 container "hnswdev" with the repo at /repo and data at /data.
#   tools/dev_container.sh            # ensure running
#   tools/dev_container.sh 'cmd ...'  # run a command inside (bash -lc)
set -euo pipefail
REPO_HOST="$(cd "$(dirname "$0")/.." && pwd)"
DATA_HOST="${DATA_HOST:-$HOME/hnsw-data}"
NAME="${NAME:-hnswdev}"
mkdir -p "$DATA_HOST"
if ! docker ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
  docker run -d --name "$NAME" --hostname "$NAME" \
    -v "$REPO_HOST":/repo -v "$DATA_HOST":/data -w /repo \
    -e FAISS_OPT_LEVEL=generic ubuntu:22.04 sleep infinity >/dev/null
  echo "created container $NAME"
elif [ "$(docker inspect -f '{{.State.Running}}' "$NAME")" != true ]; then
  docker start "$NAME" >/dev/null
fi
docker exec "$NAME" git config --global --add safe.directory /repo >/dev/null 2>&1 || true
if [ $# -gt 0 ]; then
  exec docker exec "$NAME" bash -lc "$*"
fi
