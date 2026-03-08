# ClashCoach AI — BEADS Task Tracker
> **BEADS** = Build, Evaluate, Assign, Deliver, Ship
> Updated: 2026-03-08 | Active Sprint: Sprint 1

---

## Legend
- `[ ]` Not started
- `[~]` In progress
- `[x]` Done
- `[!]` Blocked
- `🔴` Critical path
- `🟡` High priority
- `🟢` Normal
- `🔵` Nice to have

---

## BEAD-001 — Sprint 1: Infrastructure Skeleton + Auth
**Phase:** Foundation | **Sprint:** 1 | **Weeks:** 1–2

### AWS Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B001-A01 | CDK project scaffold (TypeScript monorepo) | 🔴 | AWS Eng | [ ] |
| B001-A02 | VPC + networking (subnets, NAT, security groups) | 🔴 | AWS Eng | [ ] |
| B001-A03 | DynamoDB table + GSI definitions | 🔴 | AWS Eng | [ ] |
| B001-A04 | Cognito User Pool (Apple + Email) + Identity Pool | 🔴 | AWS Eng | [ ] |
| B001-A05 | API Gateway REST + WebSocket setup | 🔴 | AWS Eng | [ ] |
| B001-A06 | S3 buckets: battle-replays, exports, assets (lifecycle, versioning) | 🟡 | AWS Eng | [ ] |
| B001-A07 | Secrets Manager: Claude API key, RoyaleAPI key entries | 🔴 | AWS Eng | [ ] |
| B001-A08 | CloudFront distribution + WAF OWASP rules | 🟡 | AWS Eng | [ ] |
| B001-A09 | CloudWatch dashboards + baseline alarms | 🟢 | AWS Eng | [ ] |

### Backend Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B001-B01 | Lambda monorepo structure (Python, Poetry, Powertools) | 🔴 | Backend Eng | [ ] |
| B001-B02 | Auth Lambda: Cognito pre-signup + post-confirm triggers | 🔴 | Backend Eng | [ ] |
| B001-B03 | GDPR consent model + DynamoDB schema | 🟡 | Backend Eng | [ ] |
| B001-B04 | Health check + version endpoints | 🟢 | Backend Eng | [ ] |
| B001-B05 | Local dev: SAM CLI + LocalStack compose | 🟡 | Backend Eng | [ ] |

### Swift Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B001-S01 | Xcode project: universal SwiftUI (iOS 17+ / macOS 14+) | 🔴 | Swift Eng | [ ] |
| B001-S02 | SwiftData models: User, Battle, CoachingSession, Deck | 🔴 | Swift Eng | [ ] |
| B001-S03 | Networking layer: URLSession async/await + token refresh | 🔴 | Swift Eng | [ ] |
| B001-S04 | Sign in with Apple + Cognito JWT flow | 🔴 | Swift Eng | [ ] |
| B001-S05 | Keychain wrapper for secure token storage | 🟡 | Swift Eng | [ ] |

### UI Designer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B001-D01 | Competitive analysis (3 existing CR coaching apps) | 🟡 | UI Designer | [ ] |
| B001-D02 | User journey maps for 3 personas | 🟡 | UI Designer | [ ] |
| B001-D03 | Design system: colors, typography, SF Symbols palette | 🔴 | UI Designer | [ ] |
| B001-D04 | Figma HiFi: Onboarding + Auth screens | 🔴 | UI Designer | [ ] |
| B001-D05 | Figma WF: Home dashboard wireframes | 🟡 | UI Designer | [ ] |

---

## BEAD-002 — Sprint 2: Battle Ingestion + Basic AI
**Phase:** Foundation | **Sprint:** 2 | **Weeks:** 3–4

### Backend Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B002-B01 | Clash Royale API client (battle log, player stats, cards) | 🔴 | Backend Eng | [ ] |
| B002-B02 | Battle ingestion Lambda (CR API → DynamoDB) | 🔴 | Backend Eng | [ ] |
| B002-B03 | SQS queue for async battle processing + DLQ | 🔴 | Backend Eng | [ ] |
| B002-B04 | Battle data models + normalization (card IDs → names) | 🟡 | Backend Eng | [ ] |

### AI Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B002-AI01 | Claude API client wrapper (retry, rate limit, cost tracking) | 🔴 | AI Eng | [ ] |
| B002-AI02 | Battle analyst system prompt v1 (CR expert persona) | 🔴 | AI Eng + CR Expert | [ ] |
| B002-AI03 | Battle analysis Lambda: tool use (identify_mistakes, rate_efficiency) | 🔴 | AI Eng | [ ] |
| B002-AI04 | CoachingReport structured output model | 🔴 | AI Eng | [ ] |
| B002-AI05 | Prompt versioning system (S3-backed, git-tagged) | 🟡 | AI Eng | [ ] |
| B002-AI06 | Unit tests: prompt outputs + edge cases | 🟡 | AI Eng | [ ] |

### Swift Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B002-S01 | Battle list screen (recent 20 battles, pull to refresh) | 🔴 | Swift Eng | [ ] |
| B002-S02 | Battle detail screen (towers, elixir, cards used) | 🔴 | Swift Eng | [ ] |
| B002-S03 | API integration: fetch battles from backend | 🔴 | Swift Eng | [ ] |
| B002-S04 | Loading states + error handling pattern library | 🟡 | Swift Eng | [ ] |

### UI Designer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B002-D01 | Figma HiFi: Battle list + detail screens | 🔴 | UI Designer | [ ] |
| B002-D02 | AI coaching card component system | 🔴 | UI Designer | [ ] |
| B002-D03 | Animation concepts: streaming AI response reveal | 🟡 | UI Designer | [ ] |

---

## BEAD-003 — Sprint 3: GDPR + Deck Builder
**Phase:** Foundation | **Sprint:** 3 | **Weeks:** 5–6

### Backend Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B003-B01 | GDPR consent endpoints (POST/GET/PUT) | 🔴 | Backend Eng | [ ] |
| B003-B02 | Data export Lambda (JSON → S3 → signed URL) | 🔴 | Backend Eng | [ ] |
| B003-B03 | Data erasure Lambda (cascade delete, audit log) | 🔴 | Backend Eng | [ ] |
| B003-B04 | Privacy policy versioned content endpoint | 🟡 | Backend Eng | [ ] |

### AI Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B003-AI01 | Deck builder system prompt (playstyle-aware) | 🔴 | AI Eng | [ ] |
| B003-AI02 | Deck analysis Lambda (synergies, weaknesses, counters) | 🔴 | AI Eng | [ ] |
| B003-AI03 | Claude tool: suggest_deck_variants with card constraints | 🟡 | AI Eng | [ ] |

### TypeScript Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B003-T01 | Admin dashboard scaffold (Next.js 15 + TypeScript) | 🟡 | TS Eng | [ ] |
| B003-T02 | Admin Cognito auth | 🟡 | TS Eng | [ ] |
| B003-T03 | User management: search, suspend, GDPR action buttons | 🔴 | TS Eng | [ ] |
| B003-T04 | CDK deploy to CloudFront/S3 | 🟡 | TS Eng | [ ] |

### Swift Engineer
| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B003-S01 | Consent UI: granular toggles (analytics, AI, marketing) | 🔴 | Swift Eng | [ ] |
| B003-S02 | Privacy settings screen | 🔴 | Swift Eng | [ ] |
| B003-S03 | Data export request UI | 🔴 | Swift Eng | [ ] |
| B003-S04 | Account deletion flow (confirmation, cooldown) | 🔴 | Swift Eng | [ ] |

---

## BEAD-004 — Sprint 4: Conversational Coach + Streaming
**Phase:** Core AI | **Sprint:** 4 | **Weeks:** 7–8

| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B004-AI01 | Coaching session Lambda: streaming SSE via WebSocket | 🔴 | AI Eng | [ ] |
| B004-AI02 | Conversation history management (DynamoDB, configurable retention) | 🔴 | AI Eng | [ ] |
| B004-AI03 | Coach system prompt with user context injection | 🔴 | AI Eng + CR Expert | [ ] |
| B004-AI04 | Conversation memory compression (summarize old turns) | 🟡 | AI Eng | [ ] |
| B004-B01 | WebSocket Lambda (connect, disconnect, message router) | 🔴 | Backend Eng | [ ] |
| B004-B02 | Rate limiting: coaching sessions per tier (Free/Pro/Elite) | 🔴 | Backend Eng | [ ] |
| B004-S01 | Coaching chat UI (streaming text, typing indicator) | 🔴 | Swift Eng | [ ] |
| B004-S02 | WebSocket connection manager (reconnect, exponential backoff) | 🔴 | Swift Eng | [ ] |
| B004-S03 | Quick action chips (deck tip, meta question, replay analyze) | 🟡 | Swift Eng | [ ] |
| B004-D01 | Figma HiFi: Coaching chat screen | 🔴 | UI Designer | [ ] |

---

## BEAD-005 — Sprint 5: Trend Analysis Pipeline
**Phase:** Core AI | **Sprint:** 5 | **Weeks:** 9–10

| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B005-B01 | Aurora PostgreSQL: trend schema (CDK + migrations) | 🔴 | Backend Eng | [ ] |
| B005-B02 | Trend aggregation Lambda (daily EventBridge) | 🔴 | Backend Eng | [ ] |
| B005-B03 | Trend API endpoints (card rates, archetypes, meta score) | 🔴 | Backend Eng | [ ] |
| B005-AI01 | Meta analysis Lambda (weekly, claude-opus-4-6 + extended thinking) | 🔴 | AI Eng | [ ] |
| B005-AI02 | Meta report generation (top decks, rising cards, danger cards) | 🔴 | AI Eng + CR Expert | [ ] |
| B005-T01 | Admin trend dashboard: meta health charts | 🟡 | TS Eng | [ ] |
| B005-S01 | Trend tab: meta radar + win rate sparklines (Swift Charts) | 🔴 | Swift Eng | [ ] |
| B005-S02 | Card trend screen (30d history per card) | 🟡 | Swift Eng | [ ] |
| B005-D01 | Figma HiFi: Trends tab screens | 🔴 | UI Designer | [ ] |

---

## BEAD-006 — Sprint 6: Subscriptions + Profile
**Phase:** Core AI | **Sprint:** 6 | **Weeks:** 11–12

| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B006-S01 | StoreKit 2 integration (products, purchase, restore) | 🔴 | Swift Eng | [ ] |
| B006-S02 | Subscription paywall UI (Free/Pro/Elite) | 🔴 | Swift Eng + UI Designer | [ ] |
| B006-S03 | User profile screen (stats, trophies, win rate) | 🟡 | Swift Eng | [ ] |
| B006-B01 | StoreKit receipt validation Lambda | 🔴 | Backend Eng | [ ] |
| B006-B02 | User tier management (DynamoDB + Cognito attributes) | 🔴 | Backend Eng | [ ] |
| B006-AI01 | Weekly Elite report Lambda (claude-opus-4-6, Sunday 00:00 UTC) | 🔴 | AI Eng | [ ] |

---

## BEAD-007 — Sprint 7–8: Deck Lab + Offline + Polish
**Phase:** Trends + Polish | **Sprint:** 7–8 | **Weeks:** 13–16

| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B007-AI01 | Deck Lab: multi-turn Claude deck building | 🔴 | AI Eng | [ ] |
| B007-AI02 | Counter-deck engine | 🟡 | AI Eng | [ ] |
| B007-S01 | Deck Lab screen (card picker, elixir curve viz) | 🔴 | Swift Eng | [ ] |
| B007-S02 | Offline sync (SwiftData + background fetch) | 🟡 | Swift Eng | [ ] |
| B007-S03 | macOS polish: menu bar, keyboard shortcuts | 🟡 | Swift Eng | [ ] |
| B007-S04 | iPad optimization (split view, sidebar) | 🟢 | Swift Eng | [ ] |
| B007-S05 | Accessibility: VoiceOver, Dynamic Type | 🔴 | Swift Eng | [ ] |

---

## BEAD-008 — Sprint 9–10: Beta + Launch
**Phase:** Launch | **Sprint:** 9–10 | **Weeks:** 17–20

| ID | Task | Priority | Owner | Status |
|---|---|---|---|---|
| B008-01 | TestFlight beta (100 competitive players) | 🔴 | Swift Eng | [ ] |
| B008-02 | Crash reporting setup (Sentry) | 🔴 | Swift Eng + AWS Eng | [ ] |
| B008-03 | Prompt A/B test framework | 🟡 | AI Eng | [ ] |
| B008-04 | App Store submission | 🔴 | Swift Eng | [ ] |
| B008-05 | Mac App Store submission | 🔴 | Swift Eng | [ ] |
| B008-06 | Landing page (clashcoach.gg) | 🟡 | TS Eng | [ ] |
| B008-07 | Production runbook + on-call rotation | 🔴 | AWS Eng | [ ] |

---

## Backlog (Future Sprints)
| ID | Task | Notes |
|---|---|---|
| BACK-01 | Clan performance dashboard | Post-launch |
| BACK-02 | Discord bot (meta updates) | Post-launch |
| BACK-03 | TV app (watchOS glances) | v2 |
| BACK-04 | Tournament bracket analysis | v2 |
| BACK-05 | Voice coaching (Speech + Claude) | v2 |
| BACK-06 | Replay video export + share | v2 |

---

## Metrics Dashboard (Updated Each Sprint)

| Metric | Target | Current |
|---|---|---|
| Sprints Complete | 10 | 0 |
| Beads Done | 80+ | 0 |
| Claude API Cost/User | <$0.50/mo | TBD |
| Test Coverage | >80% | 0% |
| App Store Rating Target | 4.8+ | TBD |
| GDPR Compliance | 100% | Pending audit |

---

*History reports: `history/001-architecture-plan.md` | `history/002-sprint-plan.md` | `history/003-team-assignments.md`*
