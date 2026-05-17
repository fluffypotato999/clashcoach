# ClashCoach AI — Fine-Tuning Pipeline

This pipeline replaces the Claude API with a locally hosted, fine-tuned model
as the primary AI engine for all coaching features. No Claude dependency in
production. All inference runs on fluffy (AMD Radeon AI Pro R9700, 32GB VRAM)
via Ollama, accessed by the backend through the LiteLLM proxy.

---

## Why Local Fine-Tuned Model

| Concern | Claude API | Fine-tuned Local Model |
|---------|-----------|------------------------|
| Cost per user/month | ~$0.50+ and rising | ~$0 (hardware amortized) |
| Response latency | 1-3s (network) | 0.5-2s (local network) |
| CR domain accuracy | General knowledge | Trained on pro VODs + meta data |
| Hallucination of card stats | Common | Prevented by live card DB injection |
| Privacy | Data leaves your infra | All data stays local |
| Rate limits | Hard API limits | None |

---

## Architecture

```
YouTube VODs (pro players)
        │
        ▼
  Kilo Code (transcript extraction)
        │
        ▼
  /data/transcripts/*.json
        │
   n8n Workflow A          n8n Workflow C (weekly cron)
        │                          │
        ▼                          ▼
  Qdrant :6333              cards.json (live card stats
  (RAG store)               from official CR API — ground
                            truth for all card data)
        │
        ▼
  n8n Workflow B → /data/training/coaching_pairs.jsonl
                          │
                   LLaMA-Factory (AMD ROCm)
                   QLoRA on DeepSeek-R1-Distill-Qwen3-8B
                          │
                   LoRA adapter → merge → GGUF → Ollama
                          │
                   clash-royale-coach (Ollama model)
                          │
                   LiteLLM proxy (fluffy:4002)
                          │
        ┌─────────────────┴──────────────────────┐
        │            Backend (main.py)            │
        │  local_model_client.py (drop-in for     │
        │  Anthropic client — same interface)     │
        │                                         │
        │  /battles/analyze  ─► local model       │
        │  /coach/chat       ─► local model       │
        │  /trends/analyze   ─► local model       │
        │  /decks/analyze    ─► local model       │
        └─────────────────────────────────────────┘
```

---

## Model

**Base:** DeepSeek-R1-Distill-Qwen3-8B
- Qwen3-8B architecture + 800K reasoning samples distilled from full 671B R1
- Chain-of-thought reasoning baked in at architecture level
- ~6GB Q5_K_M quantized, runs on R9700 alongside qwen3.5-35b
- MIT license

**Fine-tuned on:**
- Pro player YouTube VOD transcripts (CoT coaching Q&A pairs)
- Card knowledge base (factual, from official CR API)
- Validated coaching examples from r/ClashRoyaleCompetitive

**Guardrail design:**
- Card stats NEVER stored in model weights — always injected from cards.json at query time
- Model trained to cite "provided card data", never recall from memory
- Weekly auto-update of cards.json from official CR API catches balance patches
- New cards added to Qdrant immediately on release — no retraining required

---

## Infrastructure

| Service | Host | Port | Purpose |
|---------|------|------|---------|
| n8n | fluffy | 5678 | Pipeline orchestration |
| Qdrant | fluffy | 6333 | Vector store (RAG) |
| Ollama | fluffy | 11434 | Model serving |
| LiteLLM proxy | fluffy | 4002 | OpenAI-compatible endpoint |
| clash-royale-coach | via Ollama | — | Fine-tuned coaching model |

---

## Setup Order

1. `pipeline/infrastructure/` — deploy n8n + Qdrant
2. `pipeline/scripts/fetch_cards.py` — populate card database
3. n8n Workflows A, B, C, D — build in n8n UI
4. `pipeline/training/` — fine-tune the model
5. `prototype/backend/local_model_client.py` — swap backend AI engine

See `docs/pipeline-design.md` for full technical reference.

---

## Backend Integration

Set `USE_LOCAL_MODEL=true` in the backend `.env` to route all AI calls
to the local model instead of Claude. The `LocalModelClient` in
`prototype/backend/local_model_client.py` matches the Anthropic client
interface used in `main.py` — no other code changes required.

```env
# prototype/backend/.env
USE_LOCAL_MODEL=true
LOCAL_MODEL_BASE_URL=http://fluffy:4002/v1
LOCAL_MODEL_API_KEY=ollama-local
LOCAL_MODEL_NAME=clash-royale-coach
CARD_DB_PATH=/data/knowledge/cards.json
QDRANT_URL=http://fluffy:6333
QDRANT_API_KEY=cr-coach-qdrant-key
```
