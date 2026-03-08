# ClashCoach AI — Team Assignments & Responsibilities
**Report:** 003 | **Date:** 2026-03-08 | **Author:** Lead Architect

---

## Team Roster & Ownership

### 1. Lead Architect + CR Expert (You)
**Domain:** Product vision, CR gameplay expertise, AI quality reviews
- Define coaching quality standards (what "good advice" means in CR)
- Review all system prompts as the CR expert authority
- Validate trend analysis outputs against real meta knowledge
- Priority triage + architectural decisions
- Weekly coaching quality reviews with AI Engineer

**CR Expert Inputs:**
- Card tier lists per season
- Meta archetypes glossary (beatdown, cycle, control, bridge spam, siege, miner chip)
- Common mistake patterns per trophy range
- Deck synergy rules and anti-synergy flags

---

### 2. Swift Engineer — iOS/macOS Lead
**Primary:** Native app development
**Stack:** Swift 6, SwiftUI, SwiftData, Combine, Swift Charts, StoreKit 2

**Owns:**
- `ios/` — Xcode project (universal iOS 17+ / macOS 14+)
- SwiftData schema and local persistence
- Networking layer (URLSession, WebSocket, streaming)
- Authentication (Sign in with Apple, Cognito JWT, Keychain)
- All SwiftUI screens (see screen inventory in BEADS.md)
- StoreKit 2 subscription flow
- Home screen + lock screen widgets (WidgetKit)
- macOS-specific: menu bar extra, keyboard shortcuts

**Collaboration:**
- Works with UI Designer: pixel-perfect Figma → SwiftUI
- Works with Backend Engineer: API contract definitions
- Works with AI Engineer: streaming UX for Claude responses

---

### 3. AI Engineer — Intelligence Lead
**Primary:** Claude API integration, prompt engineering, AI pipeline
**Stack:** Python, Anthropic SDK, FastAPI, AWS Lambda, Jupyter (eval)

**Owns:**
- `services/ai/` — all AI Lambdas
- `prompts/` — system prompt library (versioned, S3-backed)
- Battle analysis pipeline (tool use, structured output)
- Conversational coaching service (streaming, history, memory)
- Deck builder AI (constraint-aware, playstyle-sensitive)
- Meta trend analysis (extended thinking, weekly reports)
- Prompt evaluation framework (quality scoring)
- Claude API cost tracking + optimization

**Claude API Best Practices (Mandatory):**
```python
# All Claude calls must:
# 1. Use structured outputs (tool use) for data extraction
# 2. Stream for UX responsiveness (no blocking waits)
# 3. Include retry logic (exponential backoff, max 3 attempts)
# 4. Track token usage per call → CloudWatch metric
# 5. Route to correct model tier (haiku/sonnet/opus)
# 6. Never expose raw Claude responses — always validate/sanitize
# 7. Use prompt caching where applicable (repeated system prompts)
```

**Prompt Engineering Standards:**
- All prompts peer-reviewed by CR Expert (you)
- Prompts stored in `prompts/` directory, versioned in git
- Each prompt has: intent, expected output format, edge cases, test cases
- A/B testing infrastructure for prompt variants

---

### 4. Backend Engineer — Services Lead
**Primary:** Python microservices, data modeling, API design
**Stack:** Python 3.13, AWS Lambda, Lambda Powertools, DynamoDB, SQS, Aurora

**Owns:**
- `services/auth/` — Cognito triggers, user lifecycle
- `services/battles/` — CR API ingestion, normalization
- `services/gdpr/` — consent, export, erasure
- `services/trends/` — aggregation pipeline, Aurora queries
- `services/subscriptions/` — StoreKit validation, tier management
- DynamoDB single-table design (entity schemas, GSIs)
- Aurora PostgreSQL schema (trend tables, analytics)
- SQS queue definitions + DLQ handling
- OpenAPI specification (`api/openapi.yaml`)

**GDPR Accountability:**
- All new data fields must have: classification (PII/non-PII), retention period, erasure path
- Privacy Impact Assessment (PIA) template in `docs/gdpr/pia-template.md`
- Run GDPR checklist before every sprint review

---

### 5. TypeScript Engineer — Frontend/Admin Lead
**Primary:** Admin dashboard, web portal, CDK infrastructure-as-code
**Stack:** TypeScript, Next.js 15, React, Recharts, AWS CDK

**Owns:**
- `admin/` — Next.js admin dashboard
- `infra/` — AWS CDK stacks (TypeScript)
- Admin authentication (Cognito admin pool)
- User management (search, GDPR actions, tier changes)
- Trend dashboards (meta health, card analytics, revenue)
- CDK stacks: API Gateway, Lambda, DynamoDB, S3, CloudFront
- CI/CD pipeline (GitHub Actions → CDK deploy)

**CDK Stack Ownership:**
```
NetworkStack       → VPC, subnets, security groups
AuthStack          → Cognito pools, identity pool
ApiStack           → API Gateway REST + WebSocket
ComputeStack       → Lambda functions, layers, SQS
DataStack          → DynamoDB, Aurora, ElastiCache, S3
CdnStack           → CloudFront, WAF, certificates
MonitoringStack    → CloudWatch, alarms, dashboards
```

---

### 6. AWS Engineer — Infrastructure Lead
**Primary:** Cloud architecture, security, reliability, cost
**Stack:** AWS CDK, CloudWatch, X-Ray, WAF, Shield, Secrets Manager

**Owns:**
- Production AWS account structure (dev/staging/prod)
- IAM roles and policies (least privilege)
- Security: WAF rules, Shield, GuardDuty, Security Hub
- Observability: CloudWatch dashboards, X-Ray traces, alarms
- Cost management: tagging, budgets, alerts, optimization
- DR strategy: backup validation, RTO/RPO targets
- On-call runbooks

**Security Standards:**
- All Lambda execution roles: least-privilege IAM
- No hardcoded credentials anywhere (Secrets Manager only)
- S3 buckets: versioning ON, public access BLOCKED, encryption ON
- All data encrypted at rest (AES-256) and in transit (TLS 1.3)
- Quarterly security review + pen test planning

---

### 7. UI Designer — Design Lead
**Primary:** Design system, UX, visual design, brand
**Stack:** Figma, SF Symbols 5, SwiftUI design tokens

**Owns:**
- `design/` — Figma source files (exported for git reference)
- Design system: colors, typography, spacing, icons, components
- Screen designs for all iOS + macOS screens
- Animation + microinteraction specs
- App Store screenshots and preview videos
- Accessibility spec: contrast ratios, touch targets, VoiceOver

**Design Principles:**
1. **CR-Native**: Use CR visual language (gold, dark blue, card borders)
2. **Performance-First**: No decorative animations that delay perceived speed
3. **Data-Dense but Clear**: Coaches need numbers, not just prose
4. **Dark Mode**: Primary design in dark mode (matches CR game aesthetic)
5. **iOS HIG Compliant**: Follow Apple Human Interface Guidelines strictly

---

## Communication Protocol

| Meeting | Frequency | Attendees | Output |
|---|---|---|---|
| Sprint Planning | Bi-weekly | All | Sprint backlog (BEADS.md) |
| AI Quality Review | Weekly | CR Expert + AI Eng | Prompt improvements |
| Design Review | Per sprint | Design + Swift Eng | Figma sign-off |
| Security Review | Monthly | AWS Eng + Backend | Security findings |
| GDPR Review | Per sprint | Backend + All | PIA updates |
| Retrospective | Bi-weekly | All | Process improvements |

---

## Escalation Matrix

| Issue | Owner | Escalate To |
|---|---|---|
| Claude API quality | AI Engineer | CR Expert (you) |
| Production outage | AWS Engineer | All |
| GDPR complaint | Backend Engineer | Lead Architect |
| App Store rejection | Swift Engineer | Lead Architect |
| Security incident | AWS Engineer | Lead Architect + Legal |
