#!/usr/bin/env bash
# Starts the ClashCoach Pipeline Dashboard on port 4003.
# Access from Mac via Tailscale: http://<fluffy-tailscale-ip>:4003
#
# Usage:
#   nohup ./pipeline/dashboard/start_dashboard.sh > /tmp/dashboard.log 2>&1 &

set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

# n8n API key — set here so app.py can read it from the environment
export N8N_API_KEY="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIwZjEyMWI3Mi01NjU2LTQzZTgtYTkyZS03YjA4YTI3NDIxZWYiLCJpc3MiOiJuOG4iLCJhdWQiOiJwdWJsaWMtYXBpIiwianRpIjoiMzhkMjc0ZDEtNWJiNC00MDUyLThlN2ItMWU0ZDNhNjMzZDcxIiwiaWF0IjoxNzc2MDk3MzU1fQ.YUt8B3LpxpljQqoH1u3h9BY2hBSFKfnOIX-2994opFM"
export QDRANT_API_KEY="cr-coach-qdrant-key"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[dashboard] Starting ClashCoach Pipeline Dashboard on :4003"
exec python3 "$SCRIPT_DIR/app.py"
