#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_APP="${1:-${ROUTERECOVER_APP_DIR:-}}"

if [ -z "$TARGET_APP" ]; then
  if [ -d "/workspace/app" ]; then
    TARGET_APP="/workspace/app"
  else
    TARGET_APP="$(cd "$SCRIPT_DIR/../environment/app" && pwd)"
  fi
fi

echo "[solve.sh] Applying RouteRecover reference solution to: $TARGET_APP"
for fn in db.py manifest_store.py dispatch_worker.py dlq_replay.py recon_checker.py incident_ctl.py; do
  cp "$SCRIPT_DIR/ref_app/$fn" "$TARGET_APP/$fn"
done
echo "[solve.sh] Applied 6 upgraded modules cleanly."
