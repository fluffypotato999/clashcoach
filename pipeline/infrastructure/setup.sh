#!/bin/bash
# pipeline/infrastructure/setup.sh
# Run on fluffy. Sets up all directories, starts n8n + Qdrant, pulls embedding
# model, and creates the Qdrant collection. Run once before anything else.

set -euo pipefail
GREEN='\033[0;32m'; CYAN='\033[0;36m'; NC='\033[0m'
step() { echo -e "\n${CYAN}▶ $1${NC}"; }

step "Creating data directories"
sudo mkdir -p /data/transcripts /data/training /data/knowledge /data/models
sudo chown -R "$USER:$USER" /data/

step "Starting n8n + Qdrant"
cd "$(dirname "$0")"
docker compose up -d
echo "Waiting for Qdrant to be ready..."
until curl -sf http://localhost:6333/readyz > /dev/null; do sleep 2; done

step "Pulling embedding model into Ollama"
ollama pull nomic-embed-text

step "Creating Qdrant collection (768-dim, cosine)"
curl -sf -X PUT http://localhost:6333/collections/clash_royale_coaching \
  -H "Content-Type: application/json" \
  -H "api-key: cr-coach-qdrant-key" \
  -d '{
    "vectors": { "size": 768, "distance": "Cosine" },
    "on_disk_payload": true,
    "hnsw_config": { "m": 16, "ef_construct": 200 }
  }' | python3 -m json.tool

step "Fetching initial card database"
python3 "$(dirname "$0")/../scripts/fetch_cards.py"

echo -e "\n${GREEN}✓ Setup complete.${NC}"
echo "  n8n:    http://fluffy:5678"
echo "  Qdrant: http://fluffy:6333/dashboard"
echo ""
echo "Next: build n8n Workflows A, B, C, D (see pipeline/docs/pipeline-design.md)"
