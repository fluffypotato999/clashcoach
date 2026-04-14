#!/usr/bin/env bash
# Watches /data/transcripts/ for new JSONs and immediately:
#   1. Triggers Workflow B (CoT pair generation) for each new transcript
#   2. Starts LLaMA-Factory SFT when MIN_PAIRS threshold is met
#
# Run alongside fetch_cr_videos.py:
#   nohup ./watch_and_train.sh > /tmp/watch_and_train.log 2>&1 &

set -euo pipefail

TRANSCRIPT_DIR="/data/transcripts"
TRAINING_DIR="/data/training"
PAIRS_FILE="$TRAINING_DIR/coaching_pairs.jsonl"
PROCESSED_LOG="$TRAINING_DIR/processed_videos.json"
MODELS_DIR="/data/models"
LORA_OUTPUT="$MODELS_DIR/clashcoach-r1-lora"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LLAMAFACTORY_BIN="$HOME/.local/bin/llamafactory-cli"
N8N_WEBHOOK="http://localhost:5678/webhook/workflow-b-trigger-d1dc5e21"

MIN_PAIRS_FOR_TRAINING=50    # start first training run sooner
RETRAIN_MULTIPLIER=2         # retrain when pair count doubles
POLL_INTERVAL=20             # seconds between transcript checks
WORKFLOW_B_WAIT=75           # seconds to wait after each Workflow B trigger

last_trained_at=0            # pair count at last training run
training_pid=0               # PID of background training process

log() { echo "[$(date '+%H:%M:%S')] $*"; }

get_processed() {
    python3 -c "
import json, pathlib
p = pathlib.Path('$PROCESSED_LOG')
data = json.loads(p.read_text()) if p.exists() else {}
print('\n'.join(data.get('processed', [])))
" 2>/dev/null || true
}

pair_count() {
    wc -l < "$PAIRS_FILE" 2>/dev/null || echo 0
}

trigger_workflow_b() {
    local vid_id="$1"
    log "  → Workflow B trigger for: $vid_id"
    curl -s -X POST "$N8N_WEBHOOK" \
         -H "Content-Type: application/json" \
         -d "{}" > /dev/null
    log "  → Waiting ${WORKFLOW_B_WAIT}s for Workflow B to complete..."
    sleep "$WORKFLOW_B_WAIT"
}

maybe_train() {
    local pairs
    pairs=$(pair_count)

    # Skip if training is already running
    if [[ "$training_pid" -ne 0 ]] && kill -0 "$training_pid" 2>/dev/null; then
        log "  Training still running (PID $training_pid, $pairs pairs) — skipping"
        return
    fi
    training_pid=0

    # First run: need MIN_PAIRS
    if [[ "$last_trained_at" -eq 0 && "$pairs" -lt "$MIN_PAIRS_FOR_TRAINING" ]]; then
        log "  $pairs pairs (need $MIN_PAIRS_FOR_TRAINING to start training)"
        return
    fi

    # Subsequent runs: need RETRAIN_MULTIPLIER× the last count
    if [[ "$last_trained_at" -gt 0 ]]; then
        local threshold=$(( last_trained_at * RETRAIN_MULTIPLIER ))
        if [[ "$pairs" -lt "$threshold" ]]; then
            log "  $pairs pairs (need $threshold = ${RETRAIN_MULTIPLIER}× last run at $last_trained_at)"
            return
        fi
    fi

    log "=== Starting LLaMA-Factory SFT ($pairs pairs) ==="
    mkdir -p "$MODELS_DIR"
    cp "$SCRIPT_DIR/dataset_info.json" "$TRAINING_DIR/dataset_info.json"

    "$LLAMAFACTORY_BIN" train "$SCRIPT_DIR/sft_config.yaml" &
    training_pid=$!
    last_trained_at="$pairs"
    log "  Training started (PID $training_pid)"
}

log "=== Watch-and-Train started ==="
log "Watching $TRANSCRIPT_DIR every ${POLL_INTERVAL}s"
log "Training threshold: $MIN_PAIRS_FOR_TRAINING pairs, then ${RETRAIN_MULTIPLIER}× each time"

while true; do
    processed=$(get_processed)

    for f in "$TRANSCRIPT_DIR"/*.json; do
        [[ -f "$f" ]] || continue
        vid_id="$(basename "$f" .json)"

        # Skip synthetic training transcripts
        [[ "$vid_id" == synthetic_* ]] && continue

        # Skip if already processed by Workflow B
        if echo "$processed" | grep -qxF "$vid_id"; then
            continue
        fi

        # New transcript — trigger Workflow B (sequential, one at a time)
        trigger_workflow_b "$vid_id"

        # Refresh processed list after the wait
        processed=$(get_processed)
    done

    # After processing any new transcripts, check if training should start
    maybe_train

    sleep "$POLL_INTERVAL"
done
