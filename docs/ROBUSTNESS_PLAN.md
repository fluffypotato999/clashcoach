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
  format-the-world commit). **Done:** Prettier + `eslint-config-prettier`,
  `npm run format` / `format:check`, CI runs `format:check` on both
  packages.

## Phase 1 — Environment & configuration cleanup

- **P1.1** Frontend env contract: `.env.example` for `declaw-frontend`,
  move the hard-coded worker URL and API base into
  `VITE_AI_WORKER_URL` / `VITE_API_BASE_URL` with the current values
  as fallbacks. Dev-only `console.error` if `VITE_SUPABASE_*`
  placeholders are detected. **Done:** `.env.example`, `vite-env.d.ts`,
  `api.ts` reads `VITE_*` with previous defaults; `supabase.ts` warns
  in `MODE === 'development'` when template Supabase values are used.
- **P1.2** Backend `validate_config()` logging missing keys at
  startup (non-fatal). `.env.example` for `declaw-backend`. **Done:**
  `validate_config()` in `config.py` + call from `create_app()`;
  `.env.example` documents keys.
- **P1.3** Move `ALLOWED_ORIGINS` in the Worker to `wrangler.toml`
  `[vars]`; add `[env.staging]` / `[env.production]` stanzas. **Done:**
  `wrangler.toml` `[vars]` + env blocks; `index.js` parses
  `env.ALLOWED_ORIGINS` (comma-separated) with safe defaults including
  `coachroyale.gg`.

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

### D8–D14 (added from deeper UI pass, 2026-04-22)

These slots came out of a line-level pass over `declaw-frontend`
(App.tsx, PlayerHeader, StatsPanel, SearchBar, BattleLog, AuthButton,
TrackedPlayers, UpgradeButton, CoachChat, AnalysisPanel, LoadingState,
index.css). They're filed in bd as tasks under the Phase D epic
(`cr-5hb`), priorities shown below.

- **D8** Safe AI-result markdown rendering *(bd: `cr-5hb.2`, p1)* —
  replace `AnalysisPanel.renderMarkdown` + `dangerouslySetInnerHTML`
  with `react-markdown` + `rehype-sanitize` + `remark-gfm` behind a
  shared `<MarkdownSafe>` component used by analysis and chat.
  Closes the XSS bug `cr-8cl`.
- **D9** `<CardIcon>` for every Supercell/OAuth CDN image *(bd:
  `cr-5hb.3`, p2)* — `onError` SVG fallback, `decoding="async"`,
  `fetchpriority` split between PlayerHeader deck (high) and battle
  tiles (low), `referrerpolicy="no-referrer"` on avatars.
- **D10** Layout-stability / CLS budget *(bd: `cr-5hb.4`, p2)* —
  lazy-init `savedTag` (App.tsx:42), match skeleton height to the
  loaded PlayerHeader, pre-allocate `min-h-[520px]` on the stats
  tab content, and gate a Web Vitals logger on `VITE_WEB_VITALS`.
- **D11** iOS sticky-header backdrop-blur seam *(bd: `cr-5hb.5`,
  p3)* — force the sticky header onto its own composite layer via
  `transform: translate3d(0,0,0)` + `will-change: backdrop-filter`
  in a reusable `.sticky-blur` utility.
- **D12** Tag input robustness *(bd: `cr-5hb.6`, p2)* —
  `inputMode`/`autoCapitalize`/`spellCheck`/`minLength`/`maxLength`/
  `pattern` attrs on the search input; strip `#` and uppercase
  live; length-aware error copy; add a Paste button behind a user
  gesture. Closes bug `cr-u50`.
- **D13** Chat + result UX *(bd: `cr-5hb.7`, p2)* — drop
  `max-h-80` nested scroll on narrow viewports, add
  `role="log" aria-live="polite"` to messages, SR-only "You:" on
  user bubbles, focus new coach messages on arrival, extract the
  typing-dots animation with an `aria-label`, blur input on send
  on mobile, stabilize Search button width during loading.
- **D14** `sonner` toast primitive + adoption *(bd: `cr-5hb.8`,
  p2)* — single primitive replaces the hand-rolled upgrade-success
  banner (App.tsx:157-169), the sync callsites (App.tsx:94-104 and
  AnalysisPanel.tsx:89-100), and the silent `TrackedPlayers.handleRemove`
  (adding "Removed @Player" + Undo for 6s, which also resolves
  D6's accidental-delete risk without a modal confirm).

### Bugs discovered during the deeper UI pass

Filed as `bug` issues with `discovered-from: cr-5hb`; the XSS and
regex bugs are `blocked-by` their respective D-slots.

- `cr-4tk` **p1** — `persistBattles` ignores the `isOnTeam` remap,
  so 2v2 / friendly battles save inverted result/crown/trophy data
  to Supabase. UI is correct; database is wrong.
- `cr-8cl` **p1 / security** — XSS in `AnalysisPanel`'s
  `renderMarkdown` + `dangerouslySetInnerHTML`. Closed by **D8**.
- `cr-b7r` **p2** — restored-session auto-search loses Supabase
  persistence because `user` is `null` on first render; the
  `handleSearch` closure captures that null and skips the `if
  (user)` branches. First-visit-after-a-week sessions stop
  accumulating history silently.
- `cr-dqx` **p2** — `BattleLog.tsx:97` reads `battle.gameMode.name`
  without optional chain; rare modes (bot/tutorial) crash the log.
- `cr-u50` **p3** — `TAG_REGEX` uses `/i` so lowercase is accepted
  but the error copy implies uppercase-only; also no min/max length
  gate. Closed by **D12**.
- `cr-au7` **p3** — `BattleLog` hides the trophy-change badge when
  the delta is exactly `0`, losing info on legitimate ±0 events.

### C. Micro-fixes that ride inside D1–D7 PRs

Not separate bd issues — attach as notes to the respective D-slot
children once they're filed so the bigger PRs don't leave them
behind.

- **In D2** — delete the global `button, a, [role="tab"]
  { min-height: 44px }` in `index.css:142-144` (it breaks
  `TrackedPlayers` `h-7 w-7` and `AnalysisPanel` `h-8` sync);
  replace with a `size="touch"` shadcn Button variant applied
  only to primary CTAs. Fix `CoachChat.tsx:59` `text-foreground/50`
  (fails AA). Extract the four near-identical `<TabsTrigger>`s in
  `App.tsx:259-286` into a local `<CoachTab>`. Add
  `group-focus-within:opacity-100` to `TrackedPlayers.tsx:55` so
  keyboard users can reach the delete/search actions.
- **In D4** — migrate `text-amber-500` / `border-amber-500/*`
  (AnalysisPanel L336-346, L351, L417, L421) and
  `text-violet-400` / `border-violet-500/*` (L371-381) to OKLCH
  theme tokens (new `--experimental` / `--custom` or reuse
  `chart-3`/`chart-4`). Six `text-[10px]` sites become a single
  `.text-overline` (11px, uppercase, tracking-wider). Delete or
  adopt the dead `--font-heading` variable in `index.css:9`.
- **In D3** — below `sm`, collapse `TabsList` in `App.tsx:258` to
  icon-only with `aria-label`; expand the active tab to show its
  label. Fixes wrap/truncate on < 360px.
- **In D5** — move a secondary `<AuthButton />` *into* the
  signed-out empty-state card (`App.tsx:315-325`) under the copy
  so the sign-in pitch and the action live together.
- **In D6** — replace `title="Sync latest battles"` on the header
  sync button (`App.tsx:195`) with `aria-label` + a visible
  hover/focus popover. Consolidate the two sync callsites
  (App.tsx:94-104 and AnalysisPanel.tsx:89-100) to a single lifted
  handler so there's one source of truth.
- **In D7** — add a `Retry` button to the error surface at
  `App.tsx:235-242` so a transient CF/API hiccup doesn't force the
  user to re-type.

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
