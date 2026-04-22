# ClashCoach / CoachRoyale

This repository contains three related bodies of work.

| Path | What it is | Status |
|---|---|---|
| `coachroyale/` | The production-bound web app: Cloudflare Pages + Worker, Flask API, Supabase Auth/DB, Lemon Squeezy payments. | Active |
| `prototype/` | Original FastAPI + SwiftUI / static-HTML prototype, local-only. | Reference |
| `pipeline/` | Fine-tuning + RAG pipeline (n8n, Qdrant, Ollama, LiteLLM) on the `fluffy` box. | Reference |

Start here if you're new:

- `coachroyale/EXTERNAL_SETUP.md` — how to provision Cloudflare, Supabase,
  Stripe/Lemon Squeezy, the Supercell Developer Portal, Discord, and
  Google OAuth.
- `coachroyale/cloud_prototype/declaw-frontend/README.md` — the web app.
- `coachroyale/cloud_prototype/supabase/migrations/` — database schema
  + RLS policies.
- `docs/ROBUSTNESS_PLAN.md` — phased hardening plan tracked on the
  `clawdad-fixes` branch.

## Branch conventions

- `main` — legacy / prototype-first snapshot.
- `dashboard` — current integration branch for the `coachroyale` web app.
- `clawdad-fixes` — incremental robustness work; see
  `docs/ROBUSTNESS_PLAN.md`.
- `feature/*` — in-progress feature branches off `dashboard`.

## Issue tracking

This repo uses [bd (beads)](https://github.com/) for task tracking.
See `BEADS.md`.
