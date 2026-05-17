# CoachRoyale Local Test Environment

Run the full CoachRoyale stack locally before deploying to Cloudflare/Hetzner.

## Prerequisites

- Python 3.11+
- Node.js 18+
- npm

## Quick Start

```bash
# 1. One-time setup
./setup.sh

# 2. Edit .env with your API keys
#    (setup.sh creates it from .env.example)

# 3. Start everything
./start.sh

# 4. Open http://localhost:5173 in your browser
```

## Services

| Service  | URL                        |
|----------|----------------------------|
| Frontend | http://localhost:5173      |
| Backend  | http://localhost:8000      |
| Health   | http://localhost:8000/api/health |

## Scripts

- `setup.sh` -- Install dependencies, create venv, create `.env`
- `start.sh` -- Start backend + frontend (Ctrl+C to stop both)
- `stop.sh` -- Kill any lingering processes
- `test_endpoints.sh` -- Smoke test all API routes

## API Keys Needed

| Key | Where to get it |
|-----|-----------------|
| CLASH_API_KEY | https://developer.clashroyale.com (IP-locked to your public IP) |
| ANTHROPIC_API_KEY | https://console.anthropic.com |
| VITE_SUPABASE_URL | Supabase dashboard -> Settings -> API |
| VITE_SUPABASE_ANON_KEY | Supabase dashboard -> Settings -> API |
| LEMONSQUEEZY_API_KEY | https://app.lemonsqueezy.com -> Settings -> API |

## Notes

- The AI worker routes (`/api/analyze`) are served directly by the Flask backend in local dev mode, so no separate Cloudflare Worker is needed.
- The frontend auto-detects `localhost` and points API calls to `http://localhost:8000/api`.
- CORS is configured to allow `localhost:5173` and `localhost:3000`.
