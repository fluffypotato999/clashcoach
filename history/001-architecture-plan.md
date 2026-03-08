# ClashCoach AI — Architecture Plan
**Report:** 001 | **Date:** 2026-03-08 | **Author:** Lead Architect + CR Expert

---

## Executive Summary

ClashCoach AI is an AI-native Clash Royale coaching platform targeting competitive players (Ladder 7000+, Path of Legends, Grand Challenges). The system delivers personalized, Claude-powered coaching through native iOS/macOS apps backed by a serverless AWS infrastructure with real-time trend analysis and full GDPR compliance.

---

## 1. Product Vision

### Target Users
| Segment | Description | Goal |
|---|---|---|
| Competitive Climbers | 5000–7500 trophies | Reach top ladder |
| Challenge Grinders | GC/CC hunters | 12-win runs |
| Clan War Athletes | CW2 performance | War day dominance |
| New Metas | Season starts | Fast meta adaptation |

### Core Value Propositions (from CR Expert perspective)
1. **Battle DNA Analysis** — AI deconstructs every mistake: wrong card timing, cycle inefficiency, elixir mismanagement
2. **Meta Pulse** — Real-time meta trend radar showing which archetypes are spiking
3. **Personalized Deck Lab** — Claude builds decks around your playstyle + skill gaps
4. **Coaching Sessions** — Conversational AI coach that knows your history
5. **Opponent Scouting** — Pre-battle intelligence on common counters to your deck

---

## 2. System Architecture

```
┌─────────────────────────────────────────────────────────┐
│                  CLIENT LAYER                           │
│  ┌─────────────────┐    ┌─────────────────────────┐   │
│  │  iOS App        │    │  macOS App              │   │
│  │  (SwiftUI)      │    │  (SwiftUI Catalyst)     │   │
│  └────────┬────────┘    └───────────┬─────────────┘   │
└───────────┼───────────────────────── ┼─────────────────┘
            │                          │
            └──────────┬───────────────┘
                       │ HTTPS/WSS
┌──────────────────────▼──────────────────────────────────┐
│                  AWS EDGE LAYER                         │
│   CloudFront CDN + WAF + Shield                        │
│   API Gateway (REST + WebSocket)                       │
└──────────┬──────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────┐
│                  COMPUTE LAYER (Lambda)                 │
│                                                         │
│  ┌───────────┐  ┌───────────┐  ┌───────────────────┐  │
│  │ Auth      │  │ Battle    │  │ AI Coach          │  │
│  │ Service   │  │ Ingestion │  │ Service           │  │
│  │ (Python)  │  │ (Python)  │  │ (Python+Claude)   │  │
│  └───────────┘  └───────────┘  └───────────────────┘  │
│                                                         │
│  ┌───────────┐  ┌───────────┐  ┌───────────────────┐  │
│  │ Trend     │  │ Deck      │  │ GDPR              │  │
│  │ Analysis  │  │ Engine    │  │ Service           │  │
│  │ (Python)  │  │ (Python)  │  │ (Python)          │  │
│  └───────────┘  └───────────┘  └───────────────────┘  │
│                                                         │
│  ┌───────────────────────────────────────────────────┐ │
│  │ Admin Dashboard API (TypeScript/Node Lambda)      │ │
│  └───────────────────────────────────────────────────┘ │
└──────────┬──────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────┐
│                  DATA LAYER                             │
│                                                         │
│  DynamoDB          S3 Buckets        ElastiCache       │
│  ├─ users          ├─ battle-        (Redis)           │
│  ├─ battles        │  replays        ├─ sessions       │
│  ├─ coaching-      ├─ ai-            ├─ rate-limits    │
│  │  sessions       │  responses      └─ meta-cache     │
│  ├─ trends         └─ exports                          │
│  └─ decks          (GDPR)                              │
│                                                         │
│  RDS Aurora (PostgreSQL) — trend analytics + reports   │
└──────────┬──────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────┐
│                  EXTERNAL APIs                          │
│   Clash Royale Official API  |  RoyaleAPI (proxy)      │
│   Anthropic Claude API       |  Apple StoreKit 2       │
└─────────────────────────────────────────────────────────┘
```

---

## 3. Team Assignments

### Team Structure
| Role | Name (Internal) | Stack | Primary Responsibility |
|---|---|---|---|
| Lead Architect + CR Expert | You | Strategy | Vision, CR domain, reviews |
| Swift Engineer | iOS/Mac Lead | Swift, SwiftUI, Combine | Native apps |
| AI Engineer | AI Lead | Python, Claude API, RAG | Coaching intelligence |
| Backend Engineer | Backend Lead | Python, FastAPI, Lambda | Services + APIs |
| TypeScript Engineer | Frontend/Admin | TypeScript, React, Next.js | Admin dashboard + web |
| AWS Engineer | Infra Lead | CDK, Terraform, IAM | Cloud infrastructure |
| UI Designer | Design Lead | Figma, SF Symbols | Design system + UX |

---

## 4. Technology Stack

### iOS/macOS
- **Language:** Swift 6, SwiftUI
- **State Management:** SwiftData + Observation framework
- **Networking:** URLSession + AsyncStream for WebSocket
- **Auth:** Sign in with Apple + AWS Cognito
- **AI:** Direct Claude API calls via streaming
- **Charts:** Swift Charts for trend visualization
- **Minimum OS:** iOS 17+, macOS 14+

### Backend (AWS Serverless)
- **Runtime:** Python 3.13 (Lambda), Node 22 (admin lambdas)
- **Framework:** AWS Lambda Powertools + FastAPI (container lambdas)
- **AI SDK:** Anthropic Python SDK (claude-sonnet-4-6 default, claude-opus-4-6 for deep analysis)
- **Infrastructure:** AWS CDK (TypeScript)
- **Auth:** AWS Cognito User Pools + Identity Pools
- **Queue:** SQS for battle processing pipeline
- **Events:** EventBridge for async workflows

### Data
- **Primary DB:** DynamoDB (single-table design)
- **Analytics DB:** Aurora Serverless v2 PostgreSQL (trend analysis)
- **Cache:** ElastiCache Redis (Serverless)
- **Search:** OpenSearch Serverless (deck/card search)
- **Blob:** S3 with intelligent tiering

### Admin
- **Framework:** Next.js 15 (TypeScript)
- **Hosting:** CloudFront + S3
- **Charts:** Recharts / D3

---

## 5. AI Architecture (Claude API)

### Model Routing Strategy
```
Request Type                    → Model              Rationale
─────────────────────────────────────────────────────────────
Quick deck tip (<500 tokens)   → claude-haiku-4-5   Speed + cost
Battle breakdown analysis      → claude-sonnet-4-6  Balanced
Deep coaching session          → claude-sonnet-4-6  Quality
Weekly report generation       → claude-opus-4-6    Depth
Trend meta analysis            → claude-sonnet-4-6  Balanced
```

### Claude Integration Patterns

#### 1. Battle Analysis Pipeline
```python
# Structured output with tool use
async def analyze_battle(battle_data: BattleData) -> CoachingReport:
    response = await anthropic.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2000,
        system=BATTLE_ANALYST_SYSTEM_PROMPT,  # CR expert persona
        tools=[
            identify_mistakes_tool,
            rate_elixir_efficiency_tool,
            suggest_improvements_tool,
        ],
        messages=[
            {"role": "user", "content": battle_data.to_prompt()}
        ]
    )
    return CoachingReport.from_claude_response(response)
```

#### 2. Conversational Coach (Streaming)
```python
# Streamed coaching session with conversation history
async def coaching_session(user_id: str, message: str):
    history = await get_coaching_history(user_id, limit=10)
    context = await get_user_context(user_id)  # stats, decks, weak areas

    async with anthropic.messages.stream(
        model="claude-sonnet-4-6",
        system=build_coach_system_prompt(context),
        messages=history + [{"role": "user", "content": message}]
    ) as stream:
        async for text in stream.text_stream:
            yield text  # SSE to client
```

#### 3. Trend Analysis
```python
# Extended thinking for complex meta analysis
async def analyze_meta_trends(trend_data: TrendData) -> MetaReport:
    response = await anthropic.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=8000,
        thinking={"type": "enabled", "budget_tokens": 5000},
        system=META_ANALYST_PROMPT,
        messages=[{"role": "user", "content": trend_data.to_prompt()}]
    )
```

### System Prompt Architecture
```
/prompts
  ├── base/
  │   ├── cr_expert.md       # CR domain knowledge base
  │   └── safety.md          # Content guardrails
  ├── roles/
  │   ├── battle_analyst.md  # Replay breakdown specialist
  │   ├── deck_builder.md    # Deck optimization expert
  │   ├── meta_analyst.md    # Trend + meta specialist
  │   └── coach.md           # Conversational coach
  └── templates/
      ├── battle_prompt.py   # Dynamic battle context builder
      └── coaching_prompt.py # User context builder
```

---

## 6. GDPR Compliance Design

### Principles Applied
| GDPR Article | Implementation |
|---|---|
| Art. 6 — Lawful basis | Explicit consent on signup, contract for service |
| Art. 7 — Consent | Granular consent UI (analytics, AI coaching, marketing) |
| Art. 13/14 — Transparency | In-app privacy notice, plain language |
| Art. 17 — Right to erasure | `/gdpr/erase` endpoint, 30-day execution SLA |
| Art. 20 — Data portability | JSON export of all personal data on demand |
| Art. 25 — Privacy by design | Pseudonymization, data minimization by default |
| Art. 32 — Security | Encryption at rest (AES-256) + in transit (TLS 1.3) |
| Art. 33 — Breach notification | Automated breach detection + 72h notification flow |

### Data Architecture for GDPR
```
User Data Classification:
  - PII (name, email, Clash tag) → encrypted DynamoDB, EU region preferred
  - Gameplay data → anonymized after 12 months
  - AI conversation history → user-controlled retention (30/90/365 days)
  - Analytics → aggregated, non-personal
  - Cookies → none beyond strictly necessary (JWT in httpOnly)
```

### GDPR Service Endpoints
```
POST /gdpr/consent          — Record consent with timestamp + version
GET  /gdpr/export           — Trigger DSAR export (async, email delivery)
DELETE /gdpr/erase          — Initiate right-to-erasure workflow
GET  /gdpr/consent-history  — Audit trail of consent changes
PUT  /gdpr/consent          — Update consent preferences
```

---

## 7. Trend Analysis System

### Data Pipeline
```
Clash Royale API (battle logs)
    ↓ (SQS batch every 15 min)
Battle Ingestion Lambda
    ↓
DynamoDB (raw battles)
    ↓ (EventBridge daily)
Trend Aggregation Lambda
    ↓
Aurora PostgreSQL (trend tables)
    ↓
Claude Meta Analysis (weekly)
    ↓
Trend Reports + Push Notifications
```

### Trend Metrics Tracked
- **Card Win Rates** — per card, per trophy range, per season
- **Deck Archetype Performance** — beatdown, control, cycle, bridge spam
- **Elixir Curve Trends** — average elixir of winning decks
- **Counter Matrix** — which decks beat which
- **Meta Velocity** — rate of meta change (stability score)
- **Personal Trend** — user's win rate delta over 7/30/90 days
- **Opponent Frequency** — what decks you face most at your trophy range

---

## 8. Monetization

| Tier | Price | Features |
|---|---|---|
| Free | $0 | 5 battle analyses/month, basic deck tips |
| Pro | $7.99/month | Unlimited analysis, coaching sessions, trends |
| Elite | $19.99/month | Pro + weekly AI report, priority Claude Opus |

StoreKit 2 on iOS/macOS, server-side receipt validation via Lambda.

---

## 9. Security Architecture

- **Auth:** Sign in with Apple (primary) + Email/Password via Cognito
- **API Auth:** JWT (Cognito) with 1h expiry, refresh tokens 30d
- **Rate Limiting:** API Gateway + Redis rate limiter (per user, per endpoint)
- **WAF Rules:** AWS WAF with OWASP Core Rule Set
- **Secrets:** AWS Secrets Manager for all API keys (Claude, RoyaleAPI)
- **Audit Log:** CloudTrail + custom audit events to DynamoDB
- **DDoS:** AWS Shield Standard
- **Pen Testing:** Scheduled quarterly

---

## 10. Non-Functional Requirements

| NFR | Target |
|---|---|
| Battle analysis latency | < 3s (Claude streaming begins < 500ms) |
| App cold start | < 1s |
| API availability | 99.9% SLA |
| Claude API cost/user/month | < $0.50 (Pro tier) |
| GDPR erasure SLA | 30 days |
| Data retention | Configurable: 30/90/365 days |
| Push notification delivery | < 5s |

---

## Next Steps → See: 002-sprint-plan.md
