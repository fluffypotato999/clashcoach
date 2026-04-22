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

## Phase D — Design polish (`declaw-frontend`)

Non-behavioral UI/UX refinements from the design critique of the
mobile-first dark-theme SPA (Vite/React 19 + Tailwind 4 + shadcn,
`max-w-lg` lockup, purple/gold OKLCH, Geist, glass cards). Each slot
is a small, independently reviewable PR. Visual-regression
screenshots before/after for each.

- **D1** Visual hierarchy in the player view. Promote **Trophies**
  and **Win Rate** to a "hero row" at the top of `StatsPanel` with
  large numbers (e.g. `text-3xl` solid gold) and subtitles; demote
  the other six stats to the existing 2-col grid. In `PlayerHeader`,
  lead with a single large trophy number with level/arena as small
  metadata; move the current deck into a collapsible "Current Deck"
  strip (or into the Stats tab). Reserve the `gold-text` gradient
  for the logo only; trophies use solid `text-primary`.
- **D2** Accessibility pass on icon-only controls and contrast.
  Add `aria-label` to every icon-only button (sync, sign-out,
  delete, edit, tab triggers where icon-only). Introduce an
  `<IconButton aria-label>` primitive. Lift `--muted-foreground`
  lightness to ~`oklch(0.7 …)` for small text (fixes the
  `text-[10px]` level chip and `text-xs` captions at small sizes).
  Replace the global `min-height: 44px` override in `index.css`
  with per-component hit-area padding so compact rows (e.g.
  `TrackedPlayers` `h-7 w-7`) stay compact while keeping ≥ 44 px
  tap targets. Add `aria-live="polite"` to the main region for
  skeleton→loaded transitions. Audit focus rings on cards using
  `overflow-hidden` (notably `PlayerHeader`) so the `--ring` isn't
  clipped. Add `inputMode="text" autoCapitalize="characters"
  spellCheck={false} maxLength={12}` to the tag search input.
- **D3** Responsive desktop layout. Replace the global `max-w-lg`
  cap with `max-w-lg md:max-w-2xl xl:max-w-5xl`; flip `StatsPanel`
  to `grid-cols-4` at `md+`, `BattleLog` to `lg:grid-cols-2`. Tabs
  stay full-width; below a small breakpoint, tabs go icon-only
  (labels via `aria-label`) with the active tab expanding to show
  its label. Keeps the mobile identity; rewards desktop users with
  parallel scanning.
- **D4** Lock design tokens; retire ad-hoc values. One pass to map
  hard-coded `rounded-xl` / `rounded-lg` / `rounded-3xl`,
  `p-3 sm:p-4` / `p-4 sm:p-6` / `p-6`, and typography
  (`text-[10px]` / `text-xs` / `text-sm` / …) onto a small token
  set: two card paddings (`p-4` dense, `p-6` hero), radius via
  `rounded-[--radius-md]` etc., and five text roles (caption,
  label, body, title, hero) exposed as utility classes or a `Text`
  component. Codify shadcn button `size` variants (`sm`, `md`,
  `touch`) and remove the global min-height override (D2).
  Consolidate the Google/Discord buttons into a single
  `<OAuthButton provider>` with brand tokens in `@theme`.
  Standardize section list spacing to `space-y-3` (tracked players
  + battle log).
- **D5** Sign-in value proposition + paywall placement. Add a
  one-liner near the Crown hero on the signed-out empty state:
  *"Sign in with Google or Discord to save players, battles, and
  AI coaching history."* Keep search as the primary CTA; the two
  provider icons become secondary. Rewrite the tag validator
  error from *"Tags only contain: 0289PYLQGRJCUV"* to *"That
  doesn't look like a Clash Royale tag."* + a small *"How do I
  find my tag?"* help popover. Move `UpgradeButton` out from
  between `PlayerHeader` and the tabs into a single dismissible
  banner below the header, and/or into the Analysis/Coach empty
  states where the paywall is contextually relevant — never more
  than one surface per session.
- **D6** Safer destructive and silent actions. Give the sync
  button (`RefreshCw`) a visible or hover/focus label, a
  success/failure toast, and a *"Last synced 3m ago"* caption.
  Protect `TrackedPlayers` delete: confirm step or move delete
  into a swipe action / overflow menu so it can't be mis-tapped
  next to "select player" (especially with the current
  `min-height: 44px` stretch). Add a *Clear saved tag* affordance
  next to the tag on the signed-out home, or only pre-fill the
  input from `localStorage` instead of auto-submitting on mount.
- **D7** Empty-state, outcome, and semantic-color consistency.
  Make the `TrackedPlayers` empty state match the home empty-state
  pattern (icon + heading + helper text), not tiny muted body
  copy. In `BattleLog`, render **Draw** at full text brightness
  with a small neutral dot marker so it reads as a distinct
  outcome (not a near-disappearing gray). Lock a tiny semantic
  palette and use it consistently: `primary`=gold (brand),
  `victory`=green, `defeat`=red, `chart-5` for charts only —
  e.g. *Win Rate* uses `victory` when ≥ 50% and `defeat` below
  (or always `primary`); *War Wins* stops using `chart-5` blue.

### Phase D exit criteria

- Lighthouse a11y ≥ 95 on the three main screens
  (signed-out home, player stats, battle log).
- Axe CLI run in CI on the built site with zero serious/critical
  issues.
- Visual-regression screenshots (mobile 390 px, tablet 768 px,
  desktop 1280 px) attached to each D-slot PR.
- No change to any API call, route, state shape, or flow — all
  diffs confined to `declaw-frontend/`.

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
16. D1 — Player view hierarchy (hero row, demote deck)
17. D4 — Design tokens + `<OAuthButton>` + retire min-height
    override (paired with D2 so compact rows survive the flip)
18. D2 — Accessibility pass (aria-labels, contrast, focus, input
    attrs, `<IconButton>` primitive)
19. D3 — Responsive desktop caps + grid bumps
20. D5 — Sign-in value prop, tag validator copy, upgrade placement
21. D6 — Sync toasts + safer delete + clear saved tag
22. D7 — Empty/draw states + semantic color lockdown
23. Enforcement: flip `WORKER_AUTH`, payments writeback (P4.5),
    CSP enforce, auth enforce — only once dashboards show zero
    legitimate failures.
