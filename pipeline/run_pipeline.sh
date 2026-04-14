#!/usr/bin/env bash
# Full CR training pipeline runner.
# 1. Ingest new YouTube videos (download + Whisper + LLM metadata)
# 2. Trigger Workflow B for each new transcript (CoT pair generation)
# 3. Run LLaMA-Factory SFT when enough new pairs have accumulated
#
# Usage: ./run_pipeline.sh [--ingest-only] [--train-only] [--min-pairs N]
# Defaults: run all stages, train when ≥200 pairs exist.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TRANSCRIPT_DIR="/data/transcripts"
TRAINING_DIR="/data/training"
PAIRS_FILE="$TRAINING_DIR/coaching_pairs.jsonl"
PROCESSED_LOG="$TRAINING_DIR/processed_videos.json"
MODELS_DIR="/data/models"
LORA_OUTPUT="$MODELS_DIR/clashcoach-r1-lora"
LLAMAFACTORY_BIN="$HOME/.local/bin/llamafactory-cli"
N8N_WEBHOOK="http://localhost:5678/webhook/workflow-b-trigger-d1dc5e21"
MIN_PAIRS_FOR_TRAINING=200
INGEST=true
TRAIN=true

# Parse flags
for arg in "$@"; do
  case $arg in
    --ingest-only) TRAIN=false ;;
    --train-only)  INGEST=false ;;
    --min-pairs)   shift; MIN_PAIRS_FOR_TRAINING="$1" ;;
  esac
done

log() { echo "[$(date '+%H:%M:%S')] $*"; }

# ---------------------------------------------------------------------------
# Stage 1: Ingest new videos
# ---------------------------------------------------------------------------
if [[ "$INGEST" == "true" ]]; then
  log "=== Stage 1: Video ingestion ==="
  BEFORE=$(ls "$TRANSCRIPT_DIR"/*.json 2>/dev/null | wc -l)
  python3 "$SCRIPT_DIR/fetch_cr_videos.py"
  AFTER=$(ls "$TRANSCRIPT_DIR"/*.json 2>/dev/null | wc -l)
  NEW_TRANSCRIPTS=$((AFTER - BEFORE))
  log "Ingested $NEW_TRANSCRIPTS new transcripts (total: $AFTER)"
fi

# ---------------------------------------------------------------------------
# Stage 2: CoT generation via Workflow B for unprocessed transcripts
# ---------------------------------------------------------------------------
log "=== Stage 2: CoT pair generation ==="

# Find transcripts not yet in processed_videos.json
PROCESSED=$(python3 -c "
import json, pathlib
log = json.loads(pathlib.Path('$PROCESSED_LOG').read_text()) if pathlib.Path('$PROCESSED_LOG').exists() else {'processed': []}
print('\n'.join(log.get('processed', [])))
" 2>/dev/null || true)

PENDING=0
for f in "$TRANSCRIPT_DIR"/*.json; do
  vid_id="$(basename "$f" .json)"
  if ! echo "$PROCESSED" | grep -qxF "$vid_id"; then
    log "  Triggering CoT for: $vid_id"
    curl -s -X POST "$N8N_WEBHOOK" -H "Content-Type: application/json" -d '{}' > /dev/null
    PENDING=$((PENDING + 1))
    # Wait for each run to complete before triggering the next (race condition fix)
    sleep 75
  fi
done
log "$PENDING transcripts sent to Workflow B"

# ---------------------------------------------------------------------------
# Stage 3: SFT training if enough pairs
# ---------------------------------------------------------------------------
if [[ "$TRAIN" == "true" ]]; then
  log "=== Stage 3: SFT training check ==="
  PAIR_COUNT=$(wc -l < "$PAIRS_FILE" 2>/dev/null || echo 0)
  log "Current coaching pairs: $PAIR_COUNT (threshold: $MIN_PAIRS_FOR_TRAINING)"

  if [[ "$PAIR_COUNT" -lt "$MIN_PAIRS_FOR_TRAINING" ]]; then
    log "Not enough pairs yet — skipping training run."
    log "Run again after more transcripts are processed."
    exit 0
  fi

  log "Threshold met — starting LLaMA-Factory SFT..."
  mkdir -p "$MODELS_DIR"

  # Register dataset — LLaMA-Factory resolves dataset_dir relative to dataset_info.json
  # The config points dataset_dir at /data/training where coaching_pairs.jsonl lives.
  # Copy our dataset_info.json there so LLaMA-Factory can find it by name.
  cp "$SCRIPT_DIR/dataset_info.json" "$TRAINING_DIR/dataset_info.json"

  "$LLAMAFACTORY_BIN" train "$SCRIPT_DIR/sft_config.yaml"
  log "Training complete. LoRA adapter saved to $LORA_OUTPUT"
fi
