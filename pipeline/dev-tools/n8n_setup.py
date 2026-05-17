#!/usr/bin/env python3
"""
n8n_setup.py — Creates all ClashCoach credentials and workflows via n8n REST API.
Run from your Mac: python3 n8n_setup.py

Requirements: pip3 install requests
"""

import json
import sys
import uuid
import requests

# ─── Config ───────────────────────────────────────────────────────────────────
N8N_URL = "http://fluffy:5678"
API_KEY  = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIwZjEyMWI3Mi01NjU2LTQzZTgtYTkyZS03YjA4YTI3NDIxZWYiLCJpc3MiOiJuOG4iLCJhdWQiOiJwdWJsaWMtYXBpIiwianRpIjoiZTllNTIzODYtMDdmNC00ZTNlLWE2NmYtZTc0NDEyN2I4MGMwIiwiaWF0IjoxNzc1NzUzMDUxfQ.8dGk6eryi9Gx-lwnycr2s656QU5qv7iqw4zx5UWFjfI"

HEADERS = {"X-N8N-API-KEY": API_KEY, "Content-Type": "application/json"}

# ─── Helpers ──────────────────────────────────────────────────────────────────
def api(method, path, data=None):
    url = f"{N8N_URL}/api/v1{path}"
    r = requests.request(method, url, headers=HEADERS, json=data, timeout=15)
    if not r.ok:
        print(f"  ERROR {r.status_code}: {r.text[:300]}")
        r.raise_for_status()
    return r.json()

def nid(): return str(uuid.uuid4())

def node(name, type_, params, pos, version=1, creds=None):
    n = {"id": nid(), "name": name, "type": type_,
         "typeVersion": version, "position": pos, "parameters": params}
    if creds:
        n["credentials"] = creds
    return n

def workflow(name, nodes, connections, active=True):
    return {"name": name, "nodes": nodes, "connections": connections,
            "settings": {"executionOrder": "v1"}, "staticData": None}

def activate(wf_id):
    try:
        api("POST", f"/workflows/{wf_id}/activate")
        print(f"    activated")
    except Exception as e:
        print(f"    (activate manually in UI: {e})")

# ─── Step 1: Credentials ──────────────────────────────────────────────────────
def create_credentials():
    print("\n── Creating credentials ─────────────────────────────────")

    # Check existing
    existing = {c["name"] for c in api("GET", "/credentials")["data"]}

    cred_ids = {}

    if "Qdrant CoachStack" not in existing:
        r = api("POST", "/credentials", {
            "name": "Qdrant CoachStack",
            "type": "qdrantApi",
            "data": {"qdrantUrl": "http://qdrant:6333", "apiKey": "cr-coach-qdrant-key"}
        })
        cred_ids["qdrant"] = r["id"]
        print(f"  ✓ Qdrant credential created: {r['id']}")
    else:
        ids = {c["name"]: c["id"] for c in api("GET", "/credentials")["data"]}
        cred_ids["qdrant"] = ids["Qdrant CoachStack"]
        print(f"  ✓ Qdrant credential already exists: {cred_ids['qdrant']}")

    if "Ollama fluffy" not in existing:
        r = api("POST", "/credentials", {
            "name": "Ollama fluffy",
            "type": "ollamaApi",
            "data": {"baseUrl": "http://host.docker.internal:11434"}
        })
        cred_ids["ollama"] = r["id"]
        print(f"  ✓ Ollama credential created: {r['id']}")
    else:
        ids = {c["name"]: c["id"] for c in api("GET", "/credentials")["data"]}
        cred_ids["ollama"] = ids["Ollama fluffy"]
        print(f"  ✓ Ollama credential already exists: {cred_ids['ollama']}")

    return cred_ids

# ─── Workflow A: Transcript Ingestion → Qdrant ────────────────────────────────
def create_workflow_a(cred_ids):
    print("\n── Workflow A: Transcript Ingestion ────────────────────")

    qdrant_cred = {"qdrantApi": {"id": cred_ids["qdrant"], "name": "Qdrant CoachStack"}}
    ollama_cred = {"ollamaApi": {"id": cred_ids["ollama"], "name": "Ollama fluffy"}}

    trigger = node("Watch Transcripts", "n8n-nodes-base.localFileTrigger", {
        "path": "/data/transcripts",
        "events": ["add"],
        "filter": "*.json"
    }, [240, 300])

    parse = node("Parse & Filter", "n8n-nodes-base.code", {
        "jsCode": r"""
const raw = JSON.parse(Buffer.from($input.first().binary.data, 'base64').toString('utf8'));

// Skip low-yield content types
if (['silent', 'entertainment'].includes(raw.content_type)) return [];

const fullText = raw.transcript.map(t => t.text).join(' ').replace(/\s+/g, ' ').trim();

return [{
  json: {
    fullText,
    video_id: raw.video_id,
    player: raw.player || 'unknown',
    title: raw.title,
    channel: raw.channel,
    deck: (raw.deck || []).join(','),
    opponent_deck: (raw.opponent_deck || []).join(','),
    upload_date: raw.upload_date,
    content_type: raw.content_type,
    result: raw.result || 'unknown',
  }
}];
"""
    }, [480, 300], version=2)

    splitter = node("Recursive Splitter", "@n8n/n8n-nodes-langchain.textSplitterRecursiveCharacterTextSplitter", {
        "chunkSize": 600,
        "chunkOverlap": 100,
    }, [800, 520])

    loader = node("Data Loader", "@n8n/n8n-nodes-langchain.documentDefaultDataLoader", {
        "dataType": "json",
        "jsonData": "={{ $json.fullText }}",
        "metadata": {
            "metadataValues": [
                {"name": "video_id",      "value": "={{ $json.video_id }}"},
                {"name": "player",        "value": "={{ $json.player }}"},
                {"name": "deck",          "value": "={{ $json.deck }}"},
                {"name": "upload_date",   "value": "={{ $json.upload_date }}"},
                {"name": "content_type",  "value": "={{ $json.content_type }}"},
            ]
        }
    }, [800, 380])

    embeddings = node("Embeddings Ollama", "@n8n/n8n-nodes-langchain.embeddingsOllama", {
        "model": "nomic-embed-text:latest"
    }, [1040, 520], creds=ollama_cred)

    qdrant_insert = node("Qdrant Insert", "@n8n/n8n-nodes-langchain.vectorStoreQdrant", {
        "mode": "insert",
        "qdrantCollection": {"__rl": True, "value": "clash_royale_coaching", "mode": "id"}
    }, [1040, 300], creds=qdrant_cred)

    nodes = [trigger, parse, splitter, loader, embeddings, qdrant_insert]

    connections = {
        trigger["name"]:     {"main":         [[{"node": parse["name"],         "type": "main",          "index": 0}]]},
        parse["name"]:       {"main":         [[{"node": qdrant_insert["name"],  "type": "main",          "index": 0}]]},
        loader["name"]:      {"ai_document":  [[{"node": qdrant_insert["name"],  "type": "ai_document",   "index": 0}]]},
        embeddings["name"]:  {"ai_embedding": [[{"node": qdrant_insert["name"],  "type": "ai_embedding",  "index": 0}]]},
        splitter["name"]:    {"ai_textSplitter": [[{"node": loader["name"],      "type": "ai_textSplitter","index": 0}]]},
    }

    r = api("POST", "/workflows", workflow("A: Transcript Ingestion", nodes, connections))
    print(f"  ✓ Created: {r['id']} — '{r['name']}'")
    activate(r["id"])
    return r["id"]


# ─── Workflow B: CoT Training Data Generator ─────────────────────────────────
def create_workflow_b():
    print("\n── Workflow B: CoT Training Data Generator ─────────────")

    trigger = node("Manual Trigger", "n8n-nodes-base.manualTrigger", {}, [240, 300])

    list_files = node("List Unprocessed", "n8n-nodes-base.code", {
        "jsCode": r"""
const { readdirSync, existsSync, readFileSync } = require('fs');
const dir = '/data/transcripts';
const logPath = '/data/training/processed_videos.json';

let processed = [];
if (existsSync(logPath)) {
  processed = JSON.parse(readFileSync(logPath)).processed || [];
}

const files = readdirSync(dir)
  .filter(f => f.endsWith('.json'))
  .filter(f => !processed.includes(f.replace('.json', '')));

if (files.length === 0) {
  throw new Error('No unprocessed transcripts found in /data/transcripts/');
}

return files.map(f => ({ json: { filename: f, path: `${dir}/${f}` } }));
"""
    }, [480, 300], version=2)

    batches = node("Split Batches", "n8n-nodes-base.splitInBatches",
                   {"batchSize": 1, "options": {}}, [720, 300])

    chunk = node("Chunk Transcript", "n8n-nodes-base.code", {
        "jsCode": r"""
const { readFileSync } = require('fs');
const raw = JSON.parse(readFileSync($input.first().json.path, 'utf8'));
const CHUNK = 1400;
const text = raw.transcript.map(t => t.text).join(' ');
const chunks = [];
for (let i = 0; i < text.length; i += 1100) {
  chunks.push({
    chunk: text.slice(i, i + CHUNK),
    player: raw.player || 'professional player',
    deck: (raw.deck || []).join(', ') || 'unknown',
    opponent_deck: (raw.opponent_deck || []).join(', ') || 'unknown',
    video_id: raw.video_id,
  });
}
return chunks.map(c => ({ json: c }));
"""
    }, [960, 300], version=2)

    gen_cot = node("Generate CoT via 35B", "n8n-nodes-base.httpRequest", {
        "method": "POST",
        "url": "http://host.docker.internal:11434/api/chat",
        "sendBody": True,
        "contentType": "json",
        "bodyParameters": {
            "parameters": [{
                "name": "=",
                "value": "={{ JSON.stringify({ model: 'qwen3.5-35b-nothink:latest', stream: false, options: { temperature: 0.3, num_ctx: 4096 }, messages: [ { role: 'system', value: 'You are an expert at creating Chain-of-Thought training data for a Clash Royale AI coaching assistant. Given a segment of pro player commentary, extract 2-4 coaching Q&A pairs where the answer includes a <think> block showing step-by-step strategic reasoning. Focus on: elixir management, matchup decisions, defensive plays, counter-push timing, spell usage. Output ONLY valid JSON array: [{\"question\":\"...\",\"think\":\"1...\\n2...\",\"answer\":\"...\"}]' }, { role: 'user', value: 'Player: ' + $json.player + '\\nMy deck: ' + $json.deck + '\\nOpponent: ' + $json.opponent_deck + '\\n\\nCommentary:\\n' + $json.chunk + '\\n\\nExtract coaching pairs:' } ] }) }}"
            }]
        },
        "options": {"timeout": 120000}
    }, [1200, 300])

    format_cot = node("Format JSONL", "n8n-nodes-base.code", {
        "jsCode": r"""
const SYSTEM = "You are an elite Clash Royale coach trained on professional player VODs, tournament commentary, and competitive meta analysis. You reason through game situations step by step before giving advice.";

let pairs;
try {
  pairs = JSON.parse($input.first().json.message.content);
} catch(e) {
  return [];
}

if (!Array.isArray(pairs)) return [];

return pairs
  .filter(p => p.question?.length > 20 && p.think?.length > 80 && p.answer?.length > 50)
  .map(p => ({
    json: {
      line: JSON.stringify({
        conversations: [
          { from: "system", value: SYSTEM },
          { from: "human",  value: p.question },
          { from: "gpt",    value: `<think>\n${p.think}\n</think>\n\n${p.answer}` }
        ],
        source_video: $('Chunk Transcript').first().json.video_id
      })
    }
  }));
"""
    }, [1440, 300], version=2)

    append = node("Append to JSONL", "n8n-nodes-base.code", {
        "jsCode": r"""
const { appendFileSync, mkdirSync } = require('fs');
mkdirSync('/data/training', { recursive: true });
const line = $input.first().json.line + '\n';
appendFileSync('/data/training/coaching_pairs.jsonl', line);
return [{ json: { written: true } }];
"""
    }, [1680, 300], version=2)

    mark_done = node("Mark Processed", "n8n-nodes-base.code", {
        "jsCode": r"""
const { writeFileSync, existsSync, readFileSync } = require('fs');
const logPath = '/data/training/processed_videos.json';
const videoId = $('Chunk Transcript').first().json.video_id;
let log = { processed: [] };
if (existsSync(logPath)) log = JSON.parse(readFileSync(logPath));
if (!log.processed.includes(videoId)) log.processed.push(videoId);
writeFileSync(logPath, JSON.stringify(log, null, 2));
return [{ json: { marked: videoId } }];
"""
    }, [1680, 480], version=2)

    nodes = [trigger, list_files, batches, chunk, gen_cot, format_cot, append, mark_done]
    connections = {
        trigger["name"]:    {"main": [[{"node": list_files["name"], "type": "main", "index": 0}]]},
        list_files["name"]: {"main": [[{"node": batches["name"],    "type": "main", "index": 0}]]},
        batches["name"]:    {"main": [[{"node": chunk["name"],      "type": "main", "index": 0}]]},
        chunk["name"]:      {"main": [[{"node": gen_cot["name"],    "type": "main", "index": 0}]]},
        gen_cot["name"]:    {"main": [[{"node": format_cot["name"], "type": "main", "index": 0}]]},
        format_cot["name"]: {"main": [[{"node": append["name"],     "type": "main", "index": 0}]]},
        append["name"]:     {"main": [[{"node": mark_done["name"],  "type": "main", "index": 0}]]},
    }

    r = api("POST", "/workflows", workflow("B: CoT Training Data Generator", nodes, connections, active=False))
    print(f"  ✓ Created: {r['id']} — '{r['name']}'  (kept inactive — run manually when ready)")
    return r["id"]


# ─── Workflow C: Card Knowledge Updater ───────────────────────────────────────
def create_workflow_c():
    print("\n── Workflow C: Card Knowledge Updater ──────────────────")

    trigger = node("Weekly Monday 3am", "n8n-nodes-base.scheduleTrigger", {
        "rule": {"interval": [{"field": "weeks", "daysOfTheWeek": [1], "triggerAtHour": 3, "triggerAtMinute": 0}]}
    }, [240, 300])

    fetch = node("Fetch CR API", "n8n-nodes-base.httpRequest", {
        "method": "GET",
        "url": "https://api.clashroyale.com/v1/cards",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Authorization", "value": "=Bearer {{ $env.CR_API_KEY }}"},
                {"name": "Accept",        "value": "application/json"}
            ]
        },
        "options": {"timeout": 10000}
    }, [480, 300])

    process = node("Normalize & Write", "n8n-nodes-base.code", {
        "jsCode": r"""
const { writeFileSync, existsSync, readFileSync, copyFileSync } = require('fs');
const OUT  = '/data/knowledge/cards.json';
const PREV = '/data/knowledge/cards_prev.json';

const raw = $input.first().json;
const newCards = (raw.items || []).map(item => ({
  id:           item.id,
  name:         item.name,
  elixir:       item.elixirCost,
  rarity:       item.rarity?.name,
  type:         item.cardCategory?.name,
  evolution:    null,
  last_updated: new Date().toISOString(),
}));

const changes = [];
if (existsSync(OUT)) {
  const prev = new Map(JSON.parse(readFileSync(OUT)).map(c => [c.name, c]));
  copyFileSync(OUT, PREV);
  for (const card of newCards) {
    const p = prev.get(card.name);
    if (!p)                     changes.push({ type: 'NEW_CARD',      card: card.name });
    else if (p.elixir !== card.elixir) changes.push({ type: 'ELIXIR_CHANGE', card: card.name, from: p.elixir, to: card.elixir });
  }
}

writeFileSync(OUT, JSON.stringify(newCards, null, 2));
return [{ json: { total: newCards.length, changes } }];
"""
    }, [720, 300], version=2)

    check = node("Changes?", "n8n-nodes-base.if", {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
            "conditions": [{"id": nid(), "leftValue": "={{ $json.changes.length }}", "rightValue": 0, "operator": {"type": "number", "operation": "gt"}}],
            "combinator": "and"
        }
    }, [960, 300])

    log_changes = node("Log Changes", "n8n-nodes-base.code", {
        "jsCode": r"""
const changes = $input.first().json.changes;
const total   = $input.first().json.total;
console.log(`Card DB updated: ${total} cards`);
changes.forEach(c => {
  if (c.type === 'NEW_CARD')      console.log(`  NEW CARD: ${c.card} — add to counters.json + Qdrant`);
  if (c.type === 'ELIXIR_CHANGE') console.log(`  ELIXIR CHANGE: ${c.card} ${c.from} → ${c.to}`);
});
return $input.all();
"""
    }, [1200, 240], version=2)

    nodes = [trigger, fetch, process, check, log_changes]
    connections = {
        trigger["name"]: {"main": [[{"node": fetch["name"],        "type": "main", "index": 0}]]},
        fetch["name"]:   {"main": [[{"node": process["name"],      "type": "main", "index": 0}]]},
        process["name"]: {"main": [[{"node": check["name"],        "type": "main", "index": 0}]]},
        check["name"]:   {"main": [[{"node": log_changes["name"],  "type": "main", "index": 0}], []]},
    }

    r = api("POST", "/workflows", workflow("C: Card Knowledge Updater", nodes, connections))
    print(f"  ✓ Created: {r['id']} — '{r['name']}'")
    activate(r["id"])
    return r["id"]


# ─── Workflow D: Coaching Query Handler ───────────────────────────────────────
def create_workflow_d():
    print("\n── Workflow D: Coaching Query Handler ──────────────────")

    webhook = node("POST /coaching-query", "n8n-nodes-base.webhook", {
        "httpMethod":    "POST",
        "path":          "coaching-query",
        "responseMode":  "responseNode",
        "options":       {}
    }, [240, 300])

    load_cards = node("Load Cards + Build Query", "n8n-nodes-base.code", {
        "jsCode": r"""
const { existsSync, readFileSync } = require('fs');
const { query, player_deck, opponent_deck, game_state } = $input.first().json;

// Load live card database
let cardFacts = [];
const dbPath = '/data/knowledge/cards.json';
if (existsSync(dbPath)) {
  const allCards = JSON.parse(readFileSync(dbPath));
  const allDecks = [...(player_deck || []), ...(opponent_deck || [])];
  cardFacts = allCards.filter(c =>
    allDecks.some(name => name.toLowerCase() === c.name.toLowerCase())
  ).map(c => ({ name: c.name, elixir: c.elixir, type: c.type, rarity: c.rarity }));
}

const enrichedQuery = [
  query,
  `My deck: ${(player_deck || []).join(', ')}`,
  `Opponent deck: ${(opponent_deck || []).join(', ')}`
].join('\n');

return [{
  json: {
    query,
    enrichedQuery,
    player_deck,
    opponent_deck,
    game_state: game_state || {},
    cardDatabase: JSON.stringify(cardFacts, null, 2),
  }
}];
"""
    }, [480, 300], version=2)

    embed_query = node("Embed Query", "n8n-nodes-base.httpRequest", {
        "method":      "POST",
        "url":         "http://host.docker.internal:11434/api/embed",
        "sendBody":    True,
        "contentType": "json",
        "body":        "={{ JSON.stringify({ model: 'nomic-embed-text:latest', input: $json.enrichedQuery }) }}",
        "options":     {"timeout": 15000}
    }, [720, 300])

    qdrant_search = node("Qdrant Search", "n8n-nodes-base.httpRequest", {
        "method":      "POST",
        "url":         "http://qdrant:6333/collections/clash_royale_coaching/points/search",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [{"name": "api-key", "value": "cr-coach-qdrant-key"}]
        },
        "sendBody":    True,
        "contentType": "json",
        "body":        "={{ JSON.stringify({ vector: $json.embeddings[0], limit: 6, with_payload: true, score_threshold: 0.68 }) }}",
        "options":     {"timeout": 10000}
    }, [960, 300])

    build_prompt = node("Build Coaching Prompt", "n8n-nodes-base.code", {
        "jsCode": r"""
const results  = $input.first().json.result || [];
const prevData = $('Load Cards + Build Query').first().json;

const proContext = results
  .map(r => `[${r.payload?.player || 'Pro'}]: ${r.payload?.text || ''}`)
  .join('\n\n---\n\n');

const gameStateStr = Object.keys(prevData.game_state).length > 0
  ? '\nGAME STATE:\n' + JSON.stringify(prevData.game_state, null, 2)
  : '';

const systemPrompt = `You are an elite Clash Royale coach trained on professional player VODs and tournament analysis.

STRICT CARD DATA RULES:
- ONLY reference card stats from the CARD_DATABASE provided below
- NEVER state elixir costs, damage, HP, or abilities from memory
- If a card is not in CARD_DATABASE say: "I don't have current data for [card] — it may be newly released"
- Always reason step by step in <think> tags before advising

CARD_DATABASE (current):
${prevData.cardDatabase}`;

const userMessage = `QUERY: ${prevData.query}

MY DECK: ${(prevData.player_deck || []).join(', ')}
OPPONENT DECK: ${(prevData.opponent_deck || []).join(', ')}${gameStateStr}

PRO PLAYER CONTEXT:
${proContext || 'No relevant pro player footage found for this matchup.'}

Analyze and provide coaching advice:`;

return [{ json: { systemPrompt, userMessage } }];
"""
    }, [1200, 300], version=2)

    query_model = node("Query clash-royale-coach", "n8n-nodes-base.httpRequest", {
        "method":      "POST",
        "url":         "http://host.docker.internal:4002/v1/chat/completions",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [{"name": "Authorization", "value": "Bearer ollama-local"}]
        },
        "sendBody":    True,
        "contentType": "json",
        "body":        "={{ JSON.stringify({ model: 'clash-royale-coach', stream: false, messages: [{ role: 'system', content: $json.systemPrompt }, { role: 'user', content: $json.userMessage }], temperature: 0.5, max_tokens: 1024 }) }}",
        "options":     {"timeout": 120000}
    }, [1440, 300])

    # While clash-royale-coach is being trained, fall back to deepseek-r1:8b
    fallback = node("Fallback: deepseek-r1:8b", "n8n-nodes-base.httpRequest", {
        "method":      "POST",
        "url":         "http://host.docker.internal:11434/api/chat",
        "sendBody":    True,
        "contentType": "json",
        "body":        "={{ JSON.stringify({ model: 'deepseek-r1:8b', stream: false, options: { temperature: 0.5, num_ctx: 4096 }, messages: [{ role: 'system', content: $('Build Coaching Prompt').first().json.systemPrompt }, { role: 'user', content: $('Build Coaching Prompt').first().json.userMessage }] }) }}",
        "options":     {"timeout": 120000}
    }, [1440, 480])

    validate = node("Validate & Format", "n8n-nodes-base.code", {
        "jsCode": r"""
const { existsSync, readFileSync } = require('fs');

// Handle both LiteLLM proxy format and raw Ollama format
const raw = $input.first().json;
let response = raw.choices?.[0]?.message?.content   // LiteLLM/OpenAI format
            || raw.message?.content                  // Ollama format
            || '';

// Extract reasoning and advice
const thinkMatch = response.match(/<think>([\s\S]*?)<\/think>/);
const reasoning  = thinkMatch?.[1]?.trim() || null;
const advice     = response.replace(/<think>[\s\S]*?<\/think>/, '').trim();

// Simple card name validation
let flagged = false;
let unknownCards = [];
if (existsSync('/data/knowledge/cards.json')) {
  const known = new Set(
    JSON.parse(readFileSync('/data/knowledge/cards.json')).map(c => c.name.toLowerCase())
  );
  const mentioned = (advice.match(/\b[A-Z][a-z]+(?:\s[A-Z][a-z]+)*\b/g) || []);
  unknownCards = mentioned.filter(m =>
    m.length > 4 &&
    !known.has(m.toLowerCase()) &&
    !['According','Based','This','Your','Their','When','After','Before'].includes(m)
  );
  flagged = unknownCards.length > 0;
}

return [{
  json: {
    advice,
    reasoning,
    flagged,
    unknown_card_references: flagged ? unknownCards : [],
    model: 'clash-royale-coach',
  }
}];
"""
    }, [1680, 300], version=2)

    respond = node("Respond", "n8n-nodes-base.respondToWebhook", {
        "respondWith": "json",
        "responseBody": "={{ JSON.stringify($json) }}"
    }, [1920, 300])

    nodes = [webhook, load_cards, embed_query, qdrant_search, build_prompt,
             query_model, fallback, validate, respond]

    connections = {
        webhook["name"]:       {"main": [[{"node": load_cards["name"],    "type": "main", "index": 0}]]},
        load_cards["name"]:    {"main": [[{"node": embed_query["name"],   "type": "main", "index": 0}]]},
        embed_query["name"]:   {"main": [[{"node": qdrant_search["name"], "type": "main", "index": 0}]]},
        qdrant_search["name"]: {"main": [[{"node": build_prompt["name"],  "type": "main", "index": 0}]]},
        build_prompt["name"]:  {"main": [[{"node": query_model["name"],   "type": "main", "index": 0}]]},
        query_model["name"]:   {"main": [[{"node": validate["name"],      "type": "main", "index": 0}]]},
        fallback["name"]:      {"main": [[{"node": validate["name"],      "type": "main", "index": 0}]]},
        validate["name"]:      {"main": [[{"node": respond["name"],       "type": "main", "index": 0}]]},
    }

    r = api("POST", "/workflows", workflow("D: Coaching Query Handler", nodes, connections))
    print(f"  ✓ Created: {r['id']} — '{r['name']}'")
    activate(r["id"])
    return r["id"]


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    print("ClashCoach n8n Setup")
    print("=" * 50)

    # Verify connection
    try:
        r = api("GET", "/workflows?limit=1")
        print(f"Connected to n8n — existing workflows: {r.get('count', 0)}")
    except Exception as e:
        print(f"ERROR: Cannot reach n8n at {N8N_URL}")
        print(f"  Make sure you're running this from a machine that can reach fluffy:5678")
        print(f"  Error: {e}")
        sys.exit(1)

    cred_ids = create_credentials()
    create_workflow_a(cred_ids)
    create_workflow_b()
    create_workflow_c()
    create_workflow_d()

    print("\n" + "=" * 50)
    print("✓ All workflows created.")
    print(f"\nOpen n8n: http://fluffy:5678")
    print("\nActive workflows:")
    print("  A: Transcript Ingestion  — watching /data/transcripts/ for new JSON files")
    print("  C: Card Knowledge Updater — runs every Monday 3am, fetches CR API")
    print("  D: Coaching Query Handler — POST http://fluffy:5678/webhook/coaching-query")
    print("\nInactive (run manually when ready):")
    print("  B: CoT Training Data Generator — run after 20+ transcripts are ingested")
    print("\nNOTE: Workflow D currently falls back to deepseek-r1:8b.")
    print("  Update the 'Query clash-royale-coach' node URL to point to LiteLLM proxy")
    print("  once clash-royale-coach is trained and registered in Ollama.")
    print("\nNOTE: Workflow C requires CR_API_KEY env var set in n8n.")
    print("  In n8n: Settings → Environment Variables → add CR_API_KEY")

if __name__ == "__main__":
    main()
