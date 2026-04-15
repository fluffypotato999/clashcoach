#!/usr/bin/env bash
# Watches /data/transcripts/ for new JSONs and immediately:
#   1. Triggers Workflow B (CoT pair generation) for each new transcript
#   2. Starts LLaMA-Factory SFT when MIN_PAIRS threshold is met
#
# Run alongside fetch_cr_videos.py:
#   nohup ./watch_and_train.sh > /tmp/watch_and_train.log 2>&1 &

set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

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

LAST_TRAINED_FILE="$TRAINING_DIR/last_trained_at.txt"
last_trained_at=0            # pair count at last successful training run
[[ -f "$LAST_TRAINED_FILE" ]] && last_trained_at=$(cat "$LAST_TRAINED_FILE")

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
         -d "{\"video_id\":\"$vid_id\"}" > /dev/null
    # No wait needed — video_id is passed explicitly so concurrent runs can't collide
}

maybe_train() {
    local pairs
    pairs=$(pair_count)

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

    # Stop Ollama to free ~24GB VRAM held by qwen3.5-35b.
    # Restarted after training completes.
    log "  Stopping Ollama to free VRAM..."
    sudo systemctl stop ollama 2>/dev/null || true
    sudo kill "$(pgrep -x ollama)" 2>/dev/null || true
    sleep 8

    # CUDA_VISIBLE_DEVICES=0: use only the R9700 — exclude Raphael integrated GPU
    # expandable_segments avoids fragmentation on large model loads
    CUDA_VISIBLE_DEVICES=0 PYTORCH_ALLOC_CONF=expandable_segments:True \
        "$LLAMAFACTORY_BIN" train "$SCRIPT_DIR/sft_config.yaml"
    local train_exit=$?
    log "  Restarting Ollama..."
    sudo systemctl start ollama 2>/dev/null || true
    sleep 5

    if [[ $train_exit -eq 0 ]]; then
        log "  Training completed successfully"
        last_trained_at="$pairs"
        echo "$pairs" > "$LAST_TRAINED_FILE"
    else
        log "  Training failed (exit $train_exit) — will retry next threshold"
        last_trained_at=0
        rm -f "$LAST_TRAINED_FILE"
    fi
    return
}

log "=== Watch-and-Train started ==="
log "Watching $TRANSCRIPT_DIR every ${POLL_INTERVAL}s"
log "Training threshold: $MIN_PAIRS_FOR_TRAINING pairs, then ${RETRAIN_MULTIPLIER}× each time"

# Track videos already triggered this session to avoid duplicate Workflow B calls.
# Cleared when a video shows up in processed_videos.json (Workflow B confirmed done).
declare -A triggered

while true; do
    processed=$(get_processed)

    for f in "$TRANSCRIPT_DIR"/*.json; do
        [[ -f "$f" ]] || continue
        vid_id="$(basename "$f" .json)"

        # Skip synthetic training transcripts
        [[ "$vid_id" == synthetic_* ]] && continue

        # Skip if Workflow B already confirmed this one done
        if echo "$processed" | grep -qxF "$vid_id"; then
            unset "triggered[$vid_id]"   # allow re-trigger if it reappears as unprocessed
            continue
        fi

        # Skip if we already fired a trigger this session and it's still in-flight
        [[ -n "${triggered[$vid_id]:-}" ]] && continue

        # New transcript — fire once and track it
        trigger_workflow_b "$vid_id"
        triggered[$vid_id]=1
    done

    # After firing any new triggers, check if training should start
    maybe_train

    sleep "$POLL_INTERVAL"
done
