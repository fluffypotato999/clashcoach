# CoachRoyale robustness plan (`clawdad-fixes`)

This plan hardens the `coachroyale` stack (Cloudflare Pages + Worker,
Flask API, Supabase) without changing behavior for a working user.
Each phase is shipped as small, independently reviewable PRs on the
`clawdad-fixes` branch.

## Guiding rules

- **No behavior change for happy-path users.** All changes are
  additive: new env vars default to current values; new checks run
  in "report only" / shadow mode first; new tests don't gate existing
  functionality.
- **One concern per PR.** Easy to revert.
- **Keep CI green the whole way.** Every change includes tests where
  it's reasonable.
- **Enforcement switches land last,** only after a week of shadow
  data shows zero legitimate failures.

---

## Phase 0 — Ground rules & safety net (no runtime change)

- **P0.1** Repo hygiene: `.editorconfig`, `.gitattributes`,
  `CODEOWNERS`, top-level `README.md`, `.gitignore` additions
  (`.wrangler/`, `coverage/`, `*.tsbuildinfo`, `.vite/`).
- **P0.2** Baseline CI workflow with three path-filtered jobs
  (frontend / backend / worker) plus Dependabot for pip, npm, and
  GitHub Actions.
- **P0.3** Pre-commit alignment: keep existing hooks, extend bandit
  to the cloud backend, add local `eslint`/`prettier` hooks for the
  frontend and worker (they only run on staged files, so no
  format-the-world commit).

## Phase 1 — Environment & configuration cleanup

- **P1.1** Frontend env contract: `.env.example` for `declaw-frontend`,
  move the hard-coded worker URL and API base into
  `VITE_AI_WORKER_URL` / `VITE_API_BASE_URL` with the current values
  as fallbacks. Dev-only `console.error` if `VITE_SUPABASE_*`
  placeholders are detected.
- **P1.2** Backend `validate_config()` logging missing keys at
  startup (non-fatal). `.env.example` for `declaw-backend`.
- **P1.3** Move `ALLOWED_ORIGINS` in the Worker to `wrangler.toml`
  `[vars]`; add `[env.staging]` / `[env.production]` stanzas.

## Phase 2 — Observability

- **P2.1** Structured logging with `request_id` middleware; Worker
  JSON logs.
- **P2.2** `/api/health` returns commit SHA, start time, and upstream
  env presence booleans; new `/api/ready`.
- **P2.3** Sentry init gated on `SENTRY_DSN` (no-op when unset) for
  frontend, Flask, and Worker.
- **P2.4** Optional Prometheus `/metrics` behind
  `METRICS_ENABLED=false`.

## Phase 3 — Robustness of existing paths

- **P3.1** Pydantic models for every route body, logging-only on
  validation failure.
- **P3.2** `requests.Session` + retry/backoff + configurable timeouts
  in `services/clash_api.py` and `services/payments.py`.
- **P3.3** Short TTL (60s) cache for `/cards` and `/player/<tag>`.
- **P3.4** Shared `utils/tags.py::normalise_tag`; refactor the two
  existing copies to import it.
- **P3.5** `utils/errors.py::json_error(...)` behind a feature flag
  so the wire format is unchanged by default.
- **P3.6** CORS logging on rejection; Worker returns no
  `Access-Control-Allow-Origin` header when origin isn't allowed
  (instead of an empty string).
- **P3.7** `useSubscription` caches per `user.id` in `sessionStorage`.

## Phase 4 — Security hardening (shadow → enforce)

- **P4.1** Supabase JWT verification middleware on Flask
  (`require_user`). Shadow mode first; frontend `authedFetch`
  attaches `Authorization: Bearer <jwt>`. Enforce on user-scoped
  routes after a week.
- **P4.2** `/api/payments/checkout` derives `user_id` / `user_email`
  from the verified JWT; `/api/payments/subscription/<user_id>`
  enforces `user_id == g.user_id`. Webhook stays unauthenticated
  (already signed).
- **P4.3** GDPR export/erase verifies the tag is in
  `tracked_players` for the authenticated user.
- **P4.4** Worker verifies Supabase JWT via JWKS (cached in KV) and
  adds Cloudflare rate limiting. Gated by
  `WORKER_AUTH=shadow|enforce`.
- **P4.5** Payments → Supabase tier propagation (writes the
  `TODO(payments)` in the webhook) behind
  `PAYMENTS_WRITE_ENABLED=false`; idempotent upsert keyed by
  `subscription_id`.
- **P4.6** `docs/SECRETS.md` rotation runbook; `gitleaks` wired into
  pre-commit and CI.
- **P4.7** Supabase OAuth redirect URL allow-list locked to the two
  Pages origins + localhost; documented in `EXTERNAL_SETUP.md`.
- **P4.8** CSP in `report-only` mode on Pages; HSTS, COOP, CORP.
  `flask-talisman` in non-forcing mode on Flask.

## Phase 5 — Tests & coverage

- **P5.1** Backend: tag util, retry logic, CORS allow-list, CR API
  normalizer edge cases, payments webhook signature matrix, tier
  mapping matrix.
- **P5.2** Frontend: `AuthButton`, `useSubscription`, `authedFetch`.
- **P5.3** Worker: vitest + Miniflare covering CORS allowed/blocked,
  invalid method, happy path with mocked AI binding.
- **P5.4** Contract snapshots of every backend response shape under
  `tests/contracts/`.

## Phase 6 — Deployment & ops polish

- **P6.1** Staging Pages/Worker projects + separate Supabase staging
  project; documented.
- **P6.2** `Dockerfile` + `docker-compose.yml` for the Flask backend
  (`gunicorn`); opt-in, current deploy path unchanged.
- **P6.3** Release automation on merge to `dashboard`: deploy
  Worker + Pages, build/push backend container.
- **P6.4** `docs/RUNBOOK.md`: secret rotation, session
  invalidation, webhook replay, migration steps, GDPR manual
  replay.

---

## PR sequence on `clawdad-fixes`

1. P0.1 + P0.2 + P0.3 — CI + hygiene ← **this branch starts here**
2. P1.1 — Frontend env contract
3. P1.2 + P1.3 — Backend config + Worker `wrangler.toml`
4. P2.1 + P2.2 — Logging + health/ready
5. P3.1 — Pydantic models (logging only on failure)
6. P3.2 + P3.3 + P3.4 — Retries, tag util, cache
7. P3.5 + P3.6 — Error envelope (flagged), CORS polish
8. P3.7 — `useSubscription` cache
9. P5.1 + P5.2 + P5.3 — Test uplift (split across 2–3 PRs)
10. P2.3 + P2.4 — Sentry + metrics (flagged off)
11. P4.1 — JWT middleware in shadow mode + `authedFetch`
12. P4.2 + P4.3 — Payments + GDPR ownership checks (shadow)
13. P4.4 — Worker JWT check (shadow)
14. P4.8 — CSP report-only, Talisman non-forcing
15. P6.1 + P6.2 + P6.3 + P6.4 — Staging, Dockerfile, release
    workflow, runbook
16. Enforcement: flip `WORKER_AUTH`, payments writeback (P4.5),
    CSP enforce, auth enforce — only once dashboards show zero
    legitimate failures.
