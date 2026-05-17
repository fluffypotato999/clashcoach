# ClashCoach / CoachRoyale

AI-native Clash Royale coaching platform. Analyzes battle replays, tracks meta trends, and delivers personalized coaching through a conversational AI powered by Claude and a locally fine-tuned model.

**Live app:** [coachroyale.gg](https://coachroyale.gg)

---

## Repository layout

| Path | What it is | Status |
|---|---|---|
| `coachroyale/` | Production web app: React/Vite frontend (Cloudflare Pages), Flask API backend, Supabase auth + DB, Lemon Squeezy payments. | Active |
| `pipeline/` | SFT data pipeline: YouTube VOD ingestion → Whisper transcription → n8n orchestration → Qdrant RAG → LLaMA-Factory fine-tuning. | Active |
| `prototype/` | Original FastAPI + SwiftUI / static-HTML prototype (local-only). | Reference |
| `design/` | UI mockups (iPhone + Mac, SVG + PNG). | Reference |
| `deploy/` | Nginx config + systemd unit for the Flask backend on `declaw.fi`. | Reference |
| `docs/` | Robustness and hardening plan. | Reference |
| `history/` | Architecture plan, sprint roadmap, team assignments. | Reference |

---

## Stack

**Web app (`coachroyale/`)**
- Frontend: React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui — deployed to Cloudflare Pages
- Backend: Python/Flask — deployed as a Cloudflare Worker via `declaw-ai-worker/`
- Auth + DB: Supabase (Postgres + RLS + Auth)
- Payments: Lemon Squeezy
- AI: Anthropic Claude API (Sonnet for coaching, Haiku for quick tips, Opus for weekly reports)

**SFT pipeline (`pipeline/`)**
- Ingestion: YouTube VOD download → Whisper transcription → chunking
- Orchestration: n8n (self-hosted) with four workflows (ingest, CoT generation, card update, coaching query)
- RAG: Qdrant vector store + `nomic-embed-text` embeddings
- Training: LLaMA-Factory LoRA fine-tune of DeepSeek-R1-Distill-Qwen-8B on AMD Ryzen AI 9 HX 370
- Serving: Ollama + LiteLLM proxy, drop-in replacement for the Claude API client
- Eval: `pipeline/eval_model.py` — fixed matchup question set, before/after comparison
- Synthetic data: `pipeline/generate_matchup_data.py` — META / RANDOM / BOTH modes, ShareGPT JSONL output

---

## Getting started

### Web app

See `coachroyale/EXTERNAL_SETUP.md` for full provisioning steps:
Cloudflare, Supabase, Lemon Squeezy, Supercell Developer Portal, Google OAuth.

```bash
cd coachroyale/cloud_prototype/declaw-frontend
npm install
npm run dev
```

Backend (Flask):
```bash
cd coachroyale/cloud_prototype/declaw-backend
pip install -r requirements.txt
cp .env.example .env   # fill in API keys
flask run
```

Local smoke test:
```bash
cd coachroyale/local_test
./start.sh
./test_endpoints.sh
```

### SFT pipeline

```bash
cd pipeline
./run_pipeline.sh          # full pipeline: ingest → train → deploy
python3 eval_model.py --model clash-royale-coach:latest --out baseline.json
python3 generate_matchup_data.py --mode both --pairs-per-matchup 3
```

---

## CI/CD

GitHub Actions (`.github/workflows/ci.yml`):
- Paths-filter: only runs relevant checks per changed directory
- Backend: ruff lint + format, bandit security scan, pytest
- Frontend: ESLint, Vitest unit tests

Pre-commit hooks (`.pre-commit-config.yaml`):
- ruff, ruff-format, bandit, trailing whitespace, private key detection, branch guard

---

## Issue tracking

This repo uses [bd (beads)](https://github.com/nicholasgasior/beads) for task tracking.
See `BEADS.md` for the current sprint state.
