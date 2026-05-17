# CoachRoyale — External Service Setup Guide

## Table of Contents
1. [Cloudflare (Pages + AI Workers)](#1-cloudflare)
2. [Supabase (Auth + Database)](#2-supabase)
3. [Stripe (Payments)](#3-stripe)
4. [Lemon Squeezy (Alternative Payments)](#4-lemon-squeezy)
5. [Supercell Developer Portal](#5-supercell-developer-portal)
6. [Discord Developer Portal](#6-discord-developer-portal)
7. [Google Cloud Console (OAuth)](#7-google-cloud-console)

---

## 1. Cloudflare

### 1a. Create Account
1. Go to https://dash.cloudflare.com/sign-up
2. Sign up with email + password
3. Verify email
4. **Do NOT add a domain** — we're using Cloudflare Pages only, DNS stays on Hetzner

### 1b. Install Wrangler CLI
```bash
npm install -g wrangler
wrangler login
# Opens browser to authenticate
```

### 1c. Deploy AI Worker
```bash
cd cloud_prototype/declaw-ai-worker
npm install
npx wrangler deploy
```
- Note the URL: `https://declaw-ai.YOUR_SUBDOMAIN.workers.dev`
- Update `cloud_prototype/declaw-frontend/src/lib/api.ts` with this URL

### 1d. Create Pages Project
```bash
cd cloud_prototype/declaw-frontend
npm run build
npx wrangler pages project create declaw-fi
npx wrangler pages deploy dist/
```
- Verify at: `https://declaw-fi.pages.dev`

### 1e. Add Custom Domain to Pages
1. In Cloudflare Dashboard → Workers & Pages → `declaw-fi` → Custom domains
2. Add `app.declaw.fi`
3. Cloudflare will verify via the CNAME record already set in Hetzner DNS Console
4. SSL certificate is provisioned automatically (may take a few minutes)

### 1f. Configure Environment Variables (Pages)
In Cloudflare Dashboard → Workers & Pages → `declaw-fi` → Settings → Environment variables:
```
VITE_SUPABASE_URL = https://xxxxx.supabase.co
VITE_SUPABASE_ANON_KEY = eyJhbGciOi...
```
Redeploy after setting these.

---

## 2. Supabase

### 2a. Create Account & Project
1. Go to https://supabase.com → "Start your project"
2. Sign up with **GitHub** (easiest)
3. Create new organization: `coachroyale`
4. Create new project:
   - **Name**: `coachroyale`
   - **Database password**: generate and save securely (you'll need this for direct DB access)
   - **Region**: `EU West (Ireland)` — closest to Hetzner Helsinki
5. Wait ~2 minutes for provisioning

### 2b. Run Database Migration
1. Go to **SQL Editor** in the Supabase dashboard
2. Click "New Query"
3. Paste the entire contents of `cloud_prototype/supabase/migrations/001_initial_schema.sql`
4. Click "Run" — this creates all 7 tables with RLS policies

### 2c. Get API Keys
Go to **Settings** → **API**:
- `Project URL`: e.g., `https://abcdefg.supabase.co`
- `anon public` key: safe for frontend (starts with `eyJhbG...`)
- `service_role` key: **NEVER expose this** — only for backend if needed

### 2d. Enable Discord Auth Provider
1. Go to **Authentication** → **Providers** → **Discord**
2. Toggle ON
3. You need `Client ID` and `Client Secret` from Discord (see Section 6)
4. **Redirect URL**: Copy the callback URL shown (e.g., `https://abcdefg.supabase.co/auth/v1/callback`)
5. Paste the Discord Client ID and Secret
6. Save

### 2e. Enable Google Auth Provider
1. Go to **Authentication** → **Providers** → **Google**
2. Toggle ON
3. You need `Client ID` and `Client Secret` from Google (see Section 7)
4. **Redirect URL**: Copy the callback URL shown
5. Paste the Google Client ID and Secret
6. Save

### 2f. Configure Auth Settings
1. Go to **Authentication** → **URL Configuration**
2. **Site URL**: `https://app.declaw.fi`
3. **Redirect URLs** (add all):
   - `https://app.declaw.fi`
   - `https://app.declaw.fi/**`
   - `https://declaw-fi.pages.dev`
   - `https://declaw-fi.pages.dev/**`
   - `http://localhost:5173` (for local dev)
   - `http://localhost:5173/**`

### 2g. Update Frontend Environment
Create `cloud_prototype/declaw-frontend/.env`:
```
VITE_SUPABASE_URL=https://abcdefg.supabase.co
VITE_SUPABASE_ANON_KEY=eyJhbGciOi...your-anon-key
```

---

## 3. Stripe (Recommended for Subscriptions)

### 3a. Create Account
1. Go to https://dashboard.stripe.com/register
2. Sign up with email
3. Complete business verification (can use individual/sole proprietor)
4. **Country**: Finland (for declaw.fi) or your country of residence
5. Activate your account (requires bank details for payouts)

### 3b. Get API Keys
Go to **Developers** → **API Keys**:
- `Publishable key` (pk_live_...): safe for frontend
- `Secret key` (sk_live_...): backend only, NEVER expose
- For testing, use the `pk_test_` and `sk_test_` keys first

### 3c. Create Product & Price
1. Go to **Products** → **Add product**
2. **Name**: CoachRoyale Pro
3. **Description**: Full AI coaching, unlimited deep analysis, weekly plans
4. **Pricing**:
   - **Recurring**: Monthly
   - **Amount**: $4.99 / month
   - **Currency**: USD (or EUR for EU users)
5. Save — note the `price_id` (e.g., `price_1Abc123...`)

### 3d. Create Customer Portal
1. Go to **Settings** → **Billing** → **Customer portal**
2. Enable the customer portal (lets users manage their own subscriptions)
3. Configure: allow cancellation, plan changes, payment method updates

### 3e. Set Up Webhook
1. Go to **Developers** → **Webhooks** → **Add endpoint**
2. **Endpoint URL**: `https://api.declaw.fi/api/stripe/webhook`
3. **Events to listen for**:
   - `checkout.session.completed` — user subscribed
   - `customer.subscription.updated` — plan changed
   - `customer.subscription.deleted` — cancelled
   - `invoice.payment_failed` — payment failed
4. Note the **Webhook signing secret** (whsec_...)

### 3f. Integration Flow
```
User clicks "Upgrade to Pro"
    → Frontend creates Stripe Checkout session via backend
    → User redirected to Stripe hosted payment page
    → User pays
    → Stripe sends webhook to api.declaw.fi
    → Backend updates Supabase: profiles.subscription_tier = 'pro'
    → Frontend reads tier on next auth check
    → Pro features unlocked
```

### 3g. Environment Variables (Backend)
Add to VPS environment:
```bash
export STRIPE_SECRET_KEY=sk_live_...
export STRIPE_WEBHOOK_SECRET=whsec_...
export STRIPE_PRICE_ID=price_1Abc123...
```

### 3h. Install Stripe SDK
Add to `cloud_prototype/declaw-backend/requirements.txt`:
```
stripe>=8.0.0
```

---

## 4. Lemon Squeezy (Alternative — Simpler EU Payments)

### Why Consider Lemon Squeezy?
- **Merchant of Record**: They handle EU VAT, sales tax, invoicing — you don't
- **Simpler setup**: No business verification needed upfront
- **Better for EU**: Automatic VAT handling for Finnish customers
- **Lower compliance burden**: They're the seller, not you
- **Trade-off**: Higher fee (5% + $0.50 vs Stripe's 2.9% + $0.30)

### 4a. Create Account
1. Go to https://app.lemonsqueezy.com/register
2. Sign up with email
3. Complete onboarding (simpler than Stripe — no bank details needed initially)

### 4b. Create Store
1. **Store name**: CoachRoyale
2. **Store URL**: Will be `coachroyale.lemonsqueezy.com` (for checkout)
3. **Currency**: USD or EUR

### 4c. Create Product
1. Go to **Products** → **New Product**
2. **Name**: CoachRoyale Pro
3. **Pricing**: $4.99/month recurring
4. **Description**: Full AI coaching for Clash Royale
5. Enable **Subscription** billing

### 4d. Get API Keys
Go to **Settings** → **API**:
- **API Key**: for backend calls
- **Signing Secret**: for webhook verification

### 4e. Set Up Webhook
1. Go to **Settings** → **Webhooks** → **Add endpoint**
2. **URL**: `https://api.declaw.fi/api/lemonsqueezy/webhook`
3. **Events**:
   - `subscription_created`
   - `subscription_updated`
   - `subscription_cancelled`
   - `subscription_payment_success`
   - `subscription_payment_failed`

### 4f. Integration Flow
Same as Stripe but simpler:
```
User clicks "Upgrade to Pro"
    → Frontend opens Lemon Squeezy checkout overlay (JS embed)
    → User pays (Lemon Squeezy handles tax/VAT)
    → Webhook fires to api.declaw.fi
    → Backend updates Supabase: profiles.subscription_tier = 'pro'
    → Pro features unlocked
```

### 4g. Stripe vs Lemon Squeezy Decision Matrix

| Factor | Stripe | Lemon Squeezy |
|--------|--------|---------------|
| Setup complexity | Medium (business verification) | Low |
| EU VAT handling | You handle it (or use Stripe Tax add-on) | Included automatically |
| Fee per transaction | 2.9% + $0.30 | 5% + $0.50 |
| On $4.99/mo | $0.44 fee → you keep $4.55 | $0.75 fee → you keep $4.24 |
| Merchant of Record | You are the seller | They are the seller |
| Payouts | Direct to bank (2 days) | Weekly (can be daily) |
| Brand control | Full customization | Limited checkout customization |
| Recommendation | **Better at scale (>$1K/mo)** | **Better to start (MVP/launch)** |

**My recommendation**: Start with **Lemon Squeezy** for launch (zero tax headaches), migrate to **Stripe** when revenue exceeds ~$1K/month.

### 4h. Receiving Payouts via PayPal

Lemon Squeezy supports PayPal payouts to 200+ countries. This is the simplest way to receive money if you don't want to set up bank wire transfers.

**Step 1: Create/Verify PayPal Business Account**
1. Go to https://www.paypal.com/business
2. Sign up for a **Business account** (or upgrade your existing personal account)
3. Verify your identity (government ID + proof of address)
4. Link a bank account for withdrawing from PayPal to your bank
5. Note your PayPal email address

**Step 2: Connect PayPal to Lemon Squeezy**
1. In Lemon Squeezy dashboard → **Settings** → **Payouts**
2. Select **PayPal** as your payout method
3. Enter your PayPal business email
4. Verify the connection (Lemon Squeezy sends a small test transfer)

**Step 3: Payout Schedule**
- Payouts are processed **twice per month** (1st and 15th)
- Minimum payout: **$5.00**
- PayPal charges no fee to receive (Lemon Squeezy covers it)
- To withdraw from PayPal to your bank: PayPal charges ~2.5% currency conversion if your bank is non-USD

**Step 4: Tax Documents**
- Lemon Squeezy sends you a **1099-K** (US) or equivalent tax summary at year-end
- Since Lemon Squeezy is the Merchant of Record, they handle VAT/sales tax collection — you only report the net income you receive
- Keep records of all payout receipts for your tax filing

**PayPal vs Bank Wire Payouts**

| Factor | PayPal | Bank Wire |
|--------|--------|-----------|
| Countries | 200+ | 79 |
| Speed | Instant to PayPal, then 1-3 days to bank | 3-5 business days |
| Fees to receive | Free from LS; ~2.5% FX to bank | Free from LS; bank may charge incoming wire fee |
| Minimum payout | $5 | $50 |
| Setup complexity | Easy (just email) | Medium (IBAN, SWIFT, bank details) |
| Recommendation | **Good for starting out** | **Better when volume is higher** |

**Tip**: Start with PayPal, switch to bank wire when monthly payouts exceed ~$500 to avoid the currency conversion fee.

---

## 5. Supercell Developer Portal

### 5a. Create API Key
1. Go to https://developer.clashroyale.com
2. Log in with your Supercell ID (the one linked to your Clash Royale account)
3. Click **My Account** → **Create New Key**
4. **Name**: CoachRoyale Production
5. **Description**: Backend API access for CoachRoyale
6. **IP Address**: `204.168.142.115` (your Hetzner VPS IP)
7. Save — note the API key

### 5b. Key Restrictions
- The key is **IP-locked** to `204.168.142.115`
- It will ONLY work from requests originating from that IP
- If VPS IP changes, you must regenerate the key
- Maximum 10 keys per account

### 5c. Environment Variable (VPS)
```bash
export CLASH_API_KEY=eyJ0eXAiOiJKV1QiLCJhbGciOi...
```

---

## 6. Discord Developer Portal

### 6a. Create Application
1. Go to https://discord.com/developers/applications
2. Click **New Application**
3. **Name**: CoachRoyale
4. Accept the terms

### 6b. Configure OAuth2
1. Go to **OAuth2** in the left sidebar
2. Note the **Client ID** and **Client Secret** (click "Reset Secret" to generate)
3. **Redirects** — Add:
   - `https://YOUR_PROJECT.supabase.co/auth/v1/callback` (get this from Supabase auth settings)
4. **Scopes**: `identify`, `email`

### 6c. Set Bot Icon (optional)
1. Go to **General Information**
2. Upload an app icon (CoachRoyale logo)
3. This appears on the Discord login consent screen

### 6d. Paste into Supabase
- Copy the Client ID and Client Secret
- Paste into Supabase Dashboard → Authentication → Providers → Discord

---

## 7. Google Cloud Console

### 7a. Create Project
1. Go to https://console.cloud.google.com
2. Click **Select a project** → **New Project**
3. **Name**: CoachRoyale
4. Create

### 7b. Enable OAuth Consent Screen
1. Go to **APIs & Services** → **OAuth consent screen**
2. **User Type**: External
3. Fill in:
   - **App name**: CoachRoyale
   - **User support email**: your email
   - **Developer contact**: your email
4. **Scopes**: Add `email` and `profile`
5. Save

### 7c. Create OAuth Credentials
1. Go to **APIs & Services** → **Credentials**
2. Click **Create Credentials** → **OAuth 2.0 Client ID**
3. **Application type**: Web application
4. **Name**: CoachRoyale Web
5. **Authorized redirect URIs** — Add:
   - `https://YOUR_PROJECT.supabase.co/auth/v1/callback`
6. Create — note the **Client ID** and **Client Secret**

### 7d. Paste into Supabase
- Copy the Client ID and Client Secret
- Paste into Supabase Dashboard → Authentication → Providers → Google

---

## Quick Reference: All Environment Variables

### VPS (api.declaw.fi — `204.168.142.115`)
```bash
# Clash Royale
export CLASH_API_KEY=eyJ0eXAiOiJKV1Qi...

# Anthropic
export ANTHROPIC_API_KEY=sk-ant-...

# Stripe (or Lemon Squeezy)
export STRIPE_SECRET_KEY=sk_live_...
export STRIPE_WEBHOOK_SECRET=whsec_...
export STRIPE_PRICE_ID=price_...

# App
export ALLOWED_ORIGINS=https://app.declaw.fi,https://declaw-fi.pages.dev
```

### Cloudflare Pages (app.declaw.fi)
```
VITE_SUPABASE_URL=https://xxxxx.supabase.co
VITE_SUPABASE_ANON_KEY=eyJhbGciOi...
```

### DNS Records (Hetzner Console)
| Record | Type | Value |
|--------|------|-------|
| declaw.fi | A | 157.90.191.197 (webhosting) |
| api.declaw.fi | A | 204.168.142.115 (VPS) |
| app.declaw.fi | CNAME | declaw-fi.pages.dev. |
| (existing) | MX | 10 www686.your-server.de. |

---

## Setup Order (Recommended)

1. **Supabase** — Create project, run migration, get keys
2. **Discord** — Create app, get OAuth credentials, paste into Supabase
3. **Google** — Create OAuth credentials, paste into Supabase
4. **Cloudflare** — Deploy AI Worker, deploy Pages, add custom domain
5. **Supercell** — Generate API key locked to VPS IP
6. **VPS** — SSH in, deploy backend, set env vars, configure nginx + gunicorn
7. **Lemon Squeezy** (or Stripe) — Create store/product, set up webhook
8. **Test** — End-to-end flow: login → search → analyze → subscribe
