# ClashCoach AI — Sprint Plan
**Report:** 002 | **Date:** 2026-03-08 | **Author:** Lead Architect

---

## Release Roadmap

```
Phase 1: Foundation         (Sprints 1–3)   Weeks 1–6
Phase 2: Core AI Features   (Sprints 4–6)   Weeks 7–12
Phase 3: Trends + Polish    (Sprints 7–9)   Weeks 13–18
Phase 4: Launch Prep        (Sprint 10)     Weeks 19–20
```

---

## Phase 1: Foundation (Weeks 1–6)

### Sprint 1 — Infra Skeleton + Auth (Week 1–2)

#### AWS Engineer
- [ ] CDK project scaffold (TypeScript)
- [ ] VPC + networking (private subnets, NAT, security groups)
- [ ] DynamoDB single-table design + GSI definitions
- [ ] Cognito User Pool (Sign in with Apple + Email)
- [ ] API Gateway REST + WebSocket APIs
- [ ] S3 buckets (battle-replays, exports, assets) with lifecycle policies
- [ ] Secrets Manager: Claude API key, RoyaleAPI key
- [ ] CloudFront distribution + WAF rules
- [ ] CloudWatch dashboards + alarms

#### Backend Engineer
- [ ] Lambda monorepo structure (Python, Poetry)
- [ ] Auth service Lambda (Cognito triggers: pre-signup, post-confirm)
- [ ] GDPR consent model + DynamoDB schema
- [ ] Health check endpoint
- [ ] Lambda Powertools setup (logging, tracing, metrics)
- [ ] Local dev environment (SAM CLI + LocalStack)

#### Swift Engineer
- [ ] Xcode project — SwiftUI, universal (iOS + macOS target)
- [ ] SwiftData models (User, Battle, CoachingSession, Deck)
- [ ] Networking layer (URLSession async/await, token refresh)
- [ ] Sign in with Apple flow + Cognito integration
- [ ] Keychain wrapper for secure token storage

#### UI Designer
- [ ] Competitive analysis (existing CR coaching apps)
- [ ] User journey map for 3 personas
- [ ] Design system: colors, typography, SF Symbols palette
- [ ] Figma: Onboarding + Auth screens (HiFi)
- [ ] Figma: Home dashboard wireframes

---

### Sprint 2 — Battle Ingestion + Basic AI (Week 3–4)

#### Backend Engineer
- [ ] Clash Royale API client (battle log, player stats, cards)
- [ ] Battle ingestion Lambda (CR API → DynamoDB)
- [ ] SQS queue for async battle processing
- [ ] Battle data models + normalization

#### AI Engineer
- [ ] Claude API client wrapper (retry, rate limit, cost tracking)
- [ ] Battle analyst system prompt (v1) — CR expert persona
- [ ] Battle analysis Lambda with tool use (identify_mistakes, rate_efficiency)
- [ ] Structured output → CoachingReport model
- [ ] Prompt versioning system (prompts stored in S3, versioned)
- [ ] Unit tests for prompt outputs + edge cases

#### Swift Engineer
- [ ] Battle list screen (recent 20 battles)
- [ ] Battle detail screen (basic stats: towers, elixir, cards)
- [ ] API integration: fetch battles from backend
- [ ] Loading states + error handling patterns

#### UI Designer
- [ ] Figma: Battle list + detail screens (HiFi)
- [ ] Figma: AI coaching card component system
- [ ] Animation concepts for AI response streaming

---

### Sprint 3 — GDPR + Deck Builder Foundation (Week 5–6)

#### Backend Engineer
- [ ] GDPR service: consent endpoints, audit trail
- [ ] Data export Lambda (generate JSON, upload to S3, email link)
- [ ] Data erasure Lambda (cascade delete across DynamoDB + S3)
- [ ] Privacy policy + terms endpoints (versioned content)

#### AI Engineer
- [ ] Deck builder system prompt (playstyle-aware)
- [ ] Deck analysis Lambda (synergies, weaknesses, counter-decks)
- [ ] Claude tool: `suggest_deck_variants` with card constraint inputs

#### TypeScript Engineer
- [ ] Admin dashboard scaffold (Next.js 15 + TypeScript)
- [ ] Auth (Cognito admin pool)
- [ ] User management views (search, suspend, GDPR actions)
- [ ] Deploy to CloudFront/S3 via CDK

#### Swift Engineer
- [ ] Consent UI: granular toggles (analytics, AI, marketing)
- [ ] Privacy settings screen
- [ ] Data export request UI
- [ ] Account deletion flow

#### UI Designer
- [ ] Figma: Deck builder screen
- [ ] Figma: GDPR/Privacy settings
- [ ] Design tokens exported to Swift (colors, spacing)

---

## Phase 2: Core AI Features (Weeks 7–12)

### Sprint 4 — Conversational Coach + Streaming (Week 7–8)

#### AI Engineer
- [ ] Coaching session Lambda (streaming SSE via API Gateway WebSocket)
- [ ] Conversation history management (DynamoDB, configurable retention)
- [ ] Coach system prompt with user context injection (stats, decks, weak areas)
- [ ] Conversation memory compression (summarize old turns with Claude)
- [ ] Context window management (sliding window + summary)

#### Backend Engineer
- [ ] WebSocket API Lambda (connect, disconnect, message routing)
- [ ] Session management service
- [ ] Rate limiting: coaching sessions per tier

#### Swift Engineer
- [ ] Coaching chat UI (streaming text, typing indicator, message bubbles)
- [ ] WebSocket connection manager (reconnect, backoff)
- [ ] AsyncStream integration for streaming responses
- [ ] Quick action chips (deck tips, meta question, replay analysis)

#### UI Designer
- [ ] Figma: Coaching chat screen (full HiFi)
- [ ] Coaching session onboarding (first-time UX)
- [ ] Skeleton loaders for all loading states

---

### Sprint 5 — Trend Analysis Pipeline (Week 9–10)

#### Backend Engineer
- [ ] Aurora PostgreSQL setup (CDK, serverless v2)
- [ ] Trend schema: card_stats, deck_stats, archetype_trends, meta_velocity
- [ ] Trend aggregation Lambda (daily EventBridge trigger)
- [ ] Trend API endpoints (card win rates, archetype performance, meta score)

#### AI Engineer
- [ ] Meta analysis Lambda (weekly, claude-opus-4-6 + extended thinking)
- [ ] Meta report generation: top decks, rising cards, danger cards
- [ ] Trend insight prompts: contextual narrative generation
- [ ] Push notification copy generation (Claude haiku for brevity)

#### TypeScript Engineer
- [ ] Admin trend dashboard: meta health charts, card win rate tables
- [ ] Recharts integration: line charts, heat maps
- [ ] Data export (CSV) for trend data

#### Swift Engineer
- [ ] Trend tab: meta radar chart, win rate sparklines
- [ ] Card trend screen (per-card 30d history)
- [ ] Push notifications: meta alerts, weekly report
- [ ] Swift Charts integration

#### UI Designer
- [ ] Figma: Trends tab screens
- [ ] Data visualization guidelines (color meanings, chart types)
- [ ] Push notification visual design

---

### Sprint 6 — Subscriptions + User Profile (Week 11–12)

#### Swift Engineer
- [ ] StoreKit 2 integration (products, purchase, restore)
- [ ] Subscription paywall UI (free vs Pro vs Elite)
- [ ] Receipt validation integration with backend
- [ ] User profile screen (stats, trophies, current deck, win rate)
- [ ] Season progress tracker

#### Backend Engineer
- [ ] StoreKit receipt validation Lambda
- [ ] User tier management (DynamoDB + Cognito custom attributes)
- [ ] Feature flag service (per-tier access control)
- [ ] Clash Royale player stats aggregation

#### AI Engineer
- [ ] Weekly AI report Lambda (Elite tier): personalized PDF-style coaching report
- [ ] Prompt: weekly performance narrative with specific actionable goals
- [ ] Batch processing: pre-generate reports Sunday 00:00 UTC

#### UI Designer
- [ ] Figma: Subscription paywall screens
- [ ] Figma: User profile + stats
- [ ] App Store screenshots (all device sizes)

---

## Phase 3: Trends + Polish (Weeks 13–18)

### Sprint 7 — Deck Lab + Opponent Scouting (Week 13–14)

#### AI Engineer
- [ ] Deck Lab: multi-turn deck building with Claude (constraint satisfaction)
- [ ] Counter-deck engine: given opponent deck → suggest best counters
- [ ] Playstyle profiler: infer aggressive/control/split from battle history

#### Backend Engineer
- [ ] Deck save/share system (DynamoDB + shareable link)
- [ ] Opponent frequency tracker (what decks you face per trophy range)
- [ ] Battle search + filter API

#### Swift Engineer
- [ ] Deck Lab screen (interactive card picker, elixir curve visualization)
- [ ] Shareable deck links (deep link + universal link)
- [ ] Opponent scouting widget (battle prep screen)
- [ ] Home screen widget (daily tip, current meta score)

---

### Sprint 8 — Performance + Offline + Polish (Week 15–16)

#### Swift Engineer
- [ ] SwiftData offline sync (battles cached locally)
- [ ] Background fetch for battle updates
- [ ] Haptics + sound design integration
- [ ] Accessibility: VoiceOver labels, Dynamic Type
- [ ] iPad optimization (split view, sidebar nav)
- [ ] macOS polish (menu bar, keyboard shortcuts, window management)

#### Backend Engineer
- [ ] API response caching (CloudFront + Redis)
- [ ] DynamoDB cost optimization (TTL, compression)
- [ ] Lambda cold start optimization (provisioned concurrency for hot paths)

#### AWS Engineer
- [ ] CloudWatch anomaly detection
- [ ] X-Ray tracing end-to-end
- [ ] Cost allocation tags + budget alerts
- [ ] DR runbook + backup validation

---

### Sprint 9 — Beta Testing + Feedback Loop (Week 17–18)

#### All Engineers
- [ ] TestFlight beta (100 competitive players)
- [ ] Crash reporting (Crashlytics or Sentry)
- [ ] In-app feedback widget
- [ ] A/B test: coaching prompt variants (Claude Sonnet vs different system prompts)
- [ ] Performance profiling (Instruments, Xcode Organizer)

#### AI Engineer
- [ ] Prompt evaluation framework: score coaching quality vs human expert
- [ ] Fine-tune system prompts based on beta feedback
- [ ] Claude cost audit: optimize token usage per feature

---

## Phase 4: Launch Prep (Weeks 19–20)

### Sprint 10 — Launch

#### TypeScript Engineer
- [ ] Public landing page (Next.js, clashcoach.gg)
- [ ] Blog/SEO foundation
- [ ] Discord bot integration (meta updates)

#### All Engineers
- [ ] App Store submission + review
- [ ] Mac App Store submission
- [ ] Production runbook
- [ ] On-call rotation setup
- [ ] Launch day monitoring dashboard

---

## Definition of Done
- Feature implemented + unit tested (>80% coverage)
- API endpoint documented (OpenAPI spec)
- UI matches Figma within 95% (design review sign-off)
- GDPR impact assessed for any new data collection
- Claude API cost estimated + tracked in budget dashboard
- Security review for any new endpoint handling PII
