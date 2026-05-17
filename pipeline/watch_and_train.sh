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
INGEST_QUEUE_FILE="/data/ingest_queue.jsonl"

MIN_PAIRS_FOR_TRAINING=50    # start first training run sooner
MAX_TRANSCRIPT_SEGMENTS=400  # skip transcripts longer than this — CoT LLM times out at 900s
RETRAIN_MULTIPLIER=2         # retrain when pair count doubles
POLL_INTERVAL=20             # seconds between transcript checks
MAX_INFLIGHT_TRIGGERS=2      # max concurrent Workflow B runs (avoids task runner saturation)
TRIGGER_TTL_SECS=900         # retry after 15 min if Workflow B errored and never wrote processed_videos.json
MAX_TRIGGER_RETRIES=5        # permanently skip after this many TTL expirations (catches 0-pair videos)

LAST_TRAINED_FILE="$TRAINING_DIR/last_trained_at.txt"
TRAINING_HISTORY="$TRAINING_DIR/training_history.jsonl"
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

    # --- Isolate GPU from Ollama for the duration of training ---
    #
    # Strategy: keep Ollama alive but evict its loaded model and block its port.
    # This prevents any in-flight request (e.g. Openclaw agent) from reloading
    # the model mid-training and causing an OOM.
    #
    # Step 1: force-unload the large LLM models from VRAM.
    # mxbai-embed-large stays loaded — it's tiny (~140MB) and used by Openclaw's
    # embedding step, which does not conflict with training VRAM.
    log "  Unloading large models from VRAM..."
    curl -s -X POST http://localhost:11434/api/generate \
        -d '{"model":"qwen3.5-35b:latest","keep_alive":0,"prompt":""}' \
        --max-time 10 > /dev/null 2>&1 || true
    curl -s -X POST http://localhost:11434/api/generate \
        -d '{"model":"qwen3.5-35b-nothink:latest","keep_alive":0,"prompt":""}' \
        --max-time 10 > /dev/null 2>&1 || true
    curl -s -X POST http://localhost:11434/api/generate \
        -d '{"model":"deepseek-r1:8b","keep_alive":0,"prompt":""}' \
        --max-time 10 > /dev/null 2>&1 || true

    # Step 2: block only the /api/chat and /api/generate endpoints via iptables
    # string match — this prevents large model reloads while leaving /api/embed
    # (used by Openclaw's Qdrant retrieval step) fully functional.
    # Use REJECT so Openclaw gets an immediate error instead of a 30s hang.
    log "  Blocking LLM inference endpoints for training window..."
    sudo iptables -I INPUT 1 -p tcp --dport 11434 \
        -m string --string "POST /api/chat" --algo bm \
        -j REJECT --reject-with tcp-reset 2>/dev/null || true
    sudo iptables -I INPUT 2 -p tcp --dport 11434 \
        -m string --string "POST /api/generate" --algo bm \
        -j REJECT --reject-with tcp-reset 2>/dev/null || true

    # Step 3: poll rocm-smi until GPU[0] VRAM used < 2GB (model fully evicted).
    local wait_secs=0
    local vram_used
    while [[ $wait_secs -lt 90 ]]; do
        vram_used=$(rocm-smi --showmeminfo vram 2>/dev/null \
            | awk '/GPU\[0\].*VRAM Total Used/ {print $NF}')
        [[ -z "$vram_used" ]] && break
        [[ "$vram_used" -lt 2000000000 ]] && break
        log "  Waiting for VRAM eviction (${vram_used} bytes in use)..."
        sleep 3
        wait_secs=$((wait_secs + 3))
    done
    log "  VRAM clear — launching LLaMA-Factory..."

    local train_start
    train_start=$(date +%s)

    # CUDA_VISIBLE_DEVICES=0: use only the R9700 — exclude Raphael integrated GPU
    # expandable_segments avoids fragmentation on large model loads
    CUDA_VISIBLE_DEVICES=0 PYTORCH_ALLOC_CONF=expandable_segments:True \
        "$LLAMAFACTORY_BIN" train "$SCRIPT_DIR/sft_config.yaml"
    local train_exit=$?

    local train_duration=$(( $(date +%s) - train_start ))

    # Step 4: remove inference blocks regardless of training outcome.
    # Loop until no matching rules remain — -D only removes one at a time and
    # multiple training runs can stack duplicate rules via -I.
    log "  Restoring Ollama inference endpoints..."
    while sudo iptables -D INPUT -p tcp --dport 11434 \
        -m string --string "POST /api/chat" --algo bm \
        -j REJECT --reject-with tcp-reset 2>/dev/null; do :; done
    while sudo iptables -D INPUT -p tcp --dport 11434 \
        -m string --string "POST /api/generate" --algo bm \
        -j REJECT --reject-with tcp-reset 2>/dev/null; do :; done

    # Track deployment state for the history log
    local versioned_gguf=""
    local deploy_outcome="skipped"

    if [[ $train_exit -eq 0 ]]; then
        log "  Training completed successfully"
        last_trained_at="$pairs"
        echo "$pairs" > "$LAST_TRAINED_FILE"

        # --- Deploy merged model to Ollama as clash-royale-coach ---
        log "  Merging LoRA adapter into base model (CPU, ~5 min)..."
        "$LLAMAFACTORY_BIN" export "$SCRIPT_DIR/export_config.yaml"
        local export_exit=$?

        if [[ $export_exit -eq 0 ]]; then
            log "  Converting merged model to GGUF (q8_0)..."
            export PATH="$HOME/.local/bin:$PATH"
            local gguf_timestamp
            gguf_timestamp=$(date +%Y%m%d-%H%M%S)
            versioned_gguf="/data/models/clash-royale-coach-${gguf_timestamp}-${pairs}pairs.gguf"
            python3 /tmp/llama.cpp/convert_hf_to_gguf.py \
                /data/models/clash-royale-coach-merged/ \
                --outfile "$versioned_gguf" \
                --outtype q8_0
            local convert_exit=$?

            if [[ $convert_exit -eq 0 ]]; then
                # Update current symlink; prune versions older than the 3 newest
                ln -sf "$versioned_gguf" /data/models/clash-royale-coach-current.gguf
                local old_ggufs
                old_ggufs=$(ls -t /data/models/clash-royale-coach-[0-9]*.gguf 2>/dev/null | tail -n +4)
                if [[ -n "$old_ggufs" ]]; then
                    echo "$old_ggufs" | xargs rm -f
                    log "  Pruned old GGUF versions (keeping 3)"
                fi

                log "  Registering clash-royale-coach with Ollama..."
                cat > /tmp/clash-royale-coach.modelfile << 'MODELEOF'
FROM /data/models/clash-royale-coach-current.gguf
PARAMETER temperature 0.5
PARAMETER num_ctx 4096
PARAMETER stop "<｜end▁of▁sentence｜>"
MODELEOF
                ollama create clash-royale-coach -f /tmp/clash-royale-coach.modelfile
                log "  clash-royale-coach deployed — Workflow D primary path now active"
                deploy_outcome="success"
            else
                log "  WARNING: GGUF conversion failed — keeping previous clash-royale-coach"
                deploy_outcome="convert_failed"
            fi
        else
            log "  WARNING: export failed (exit $export_exit) — keeping previous clash-royale-coach"
            deploy_outcome="export_failed"
        fi
    else
        log "  Training failed (exit $train_exit) — will retry next threshold"
        last_trained_at=0
        rm -f "$LAST_TRAINED_FILE"
        deploy_outcome="train_failed"
    fi

    # --- Append training history entry ---
    local gguf_size=0
    [[ -n "$versioned_gguf" && -f "$versioned_gguf" ]] && \
        gguf_size=$(stat -c%s "$versioned_gguf" 2>/dev/null || echo 0)
    printf '{"timestamp":"%s","pair_count":%d,"duration_seconds":%d,"outcome":"%s","gguf_path":"%s","gguf_size_bytes":%d}\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        "$pairs" \
        "$train_duration" \
        "$deploy_outcome" \
        "$versioned_gguf" \
        "$gguf_size" \
        >> "$TRAINING_HISTORY"
    log "  History logged → $TRAINING_HISTORY"
    return
}

process_ingest_queue() {
    # All early returns use explicit `return 0` so set -e in the caller is not triggered.
    [[ -f "$INGEST_QUEUE_FILE" ]] || return 0

    # Only 1 ingest_url.py at a time — Whisper is heavy
    if pgrep -f "ingest_url.py" > /dev/null 2>&1; then
        return 0
    fi

    # Find the first pending entry — extract id and url in one Python call to avoid double-read
    local queue_id url
    read -r queue_id url < <(python3 -c "
import json, pathlib, sys
q = pathlib.Path('$INGEST_QUEUE_FILE')
for line in q.read_text().splitlines():
    try:
        e = json.loads(line)
        if e.get('status') == 'pending' and e.get('id') and e.get('url'):
            print(e['id'], e['url'])
            sys.exit(0)
    except Exception as exc:
        print('ingest-queue parse error:', exc, file=sys.stderr)
" 2>> /tmp/ingest_url.log) || true

    if [[ -z "$url" ]]; then
        return 0
    fi

    log "  → Ingest queue: processing $url (id=$queue_id)"
    nohup python3 "$SCRIPT_DIR/ingest_url.py" "$url" --queue-id "$queue_id" \
        >> /tmp/ingest_url.log 2>&1 &
}

log "=== Watch-and-Train started ==="
log "Watching $TRANSCRIPT_DIR every ${POLL_INTERVAL}s"
log "Training threshold: $MIN_PAIRS_FOR_TRAINING pairs, then ${RETRAIN_MULTIPLIER}× each time"

# Track videos already triggered this session to avoid duplicate Workflow B calls.
# Cleared when a video shows up in processed_videos.json (Workflow B confirmed done).
# triggered_count mirrors ${#triggered[@]} but avoids bash 5.2 nounset bug on empty arrays.
declare -A triggered
declare -A triggered_at      # epoch-second when each video was triggered
declare -A triggered_retries # how many times TTL has expired for each video
triggered_count=0

while true; do
    processed=$(get_processed)

    # Expire stale in-flight entries — happens when Workflow B errors and never writes
    # to processed_videos.json, which would otherwise deadlock the trigger loop forever.
    _now=$(date +%s)
    for _vid in "${!triggered[@]}"; do
        _age=$(( _now - ${triggered_at[$_vid]:-0} ))
        if [[ $_age -gt $TRIGGER_TTL_SECS ]]; then
            _retries=$(( ${triggered_retries[$_vid]:-0} + 1 ))
            if [[ $_retries -ge $MAX_TRIGGER_RETRIES ]]; then
                log "  ✗ Giving up on $_vid after $_retries attempts — marking processed to stop retries"
                python3 -c "
import json, pathlib
p = pathlib.Path('$PROCESSED_LOG')
d = json.loads(p.read_text()) if p.exists() else {'processed': []}
if '$_vid' not in d['processed']:
    d['processed'].append('$_vid')
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, indent=2))
    tmp.replace(p)
" 2>/dev/null || true
                unset "triggered[$_vid]"
                unset "triggered_at[$_vid]"
                unset "triggered_retries[$_vid]"
            else
                log "  ⚠ Trigger TTL expired for $_vid (${_age}s, retry $_retries/$MAX_TRIGGER_RETRIES) — will retry"
                triggered_retries[$_vid]=$_retries
                unset "triggered[$_vid]"
                unset "triggered_at[$_vid]"
            fi
            triggered_count=$(( triggered_count > 0 ? triggered_count - 1 : 0 ))
        fi
    done

    for f in "$TRANSCRIPT_DIR"/*.json; do
        [[ -f "$f" ]] || continue
        vid_id="$(basename "$f" .json)"

        # Skip synthetic training transcripts
        [[ "$vid_id" == synthetic_* ]] && continue

        # Skip if Workflow B already confirmed this one done
        if echo "$processed" | grep -qxF "$vid_id"; then
            if [[ -n "${triggered[$vid_id]:-}" ]]; then
                unset "triggered[$vid_id]"
                unset "triggered_at[$vid_id]"
                unset "triggered_retries[$vid_id]"
                triggered_count=$(( triggered_count > 0 ? triggered_count - 1 : 0 ))
            fi
            continue
        fi

        # Skip transcripts that are too long — CoT generation times out after 900s
        seg_count=$(python3 -c "
import json, pathlib, sys
try:
    d = json.loads(pathlib.Path('$f').read_text())
    print(len(d.get('transcript') or d.get('segments') or []))
except Exception:
    print(0)
" 2>/dev/null || echo 0)
        if [[ "$seg_count" -gt "$MAX_TRANSCRIPT_SEGMENTS" ]]; then
            log "  Skipping $vid_id: $seg_count segments exceeds limit of $MAX_TRANSCRIPT_SEGMENTS"
            # Mark as processed so we never retry it
            python3 -c "
import json, pathlib
p = pathlib.Path('$PROCESSED_LOG')
d = json.loads(p.read_text()) if p.exists() else {'processed': []}
if '$vid_id' not in d['processed']:
    d['processed'].append('$vid_id')
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, indent=2))
    tmp.replace(p)
" 2>/dev/null || true
            continue
        fi

        # Skip if we already fired a trigger this session and it's still in-flight
        [[ -n "${triggered[$vid_id]:-}" ]] && continue

        # Throttle: don't saturate the n8n task runner with concurrent executions
        if [[ "$triggered_count" -ge "$MAX_INFLIGHT_TRIGGERS" ]]; then
            break
        fi

        # New transcript — fire once and track it
        trigger_workflow_b "$vid_id"
        triggered[$vid_id]=1
        triggered_at[$vid_id]=$(date +%s)
        triggered_count=$(( triggered_count + 1 ))
    done

    # Process any pending ingest queue entries (1 at a time — Whisper is heavy)
    process_ingest_queue

    # After firing any new triggers, check if training should start
    maybe_train

    sleep "$POLL_INTERVAL"
done
