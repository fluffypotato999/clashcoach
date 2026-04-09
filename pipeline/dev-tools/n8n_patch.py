#!/usr/bin/env python3
"""
n8n_patch.py — Fixes Workflows A and C.
Run from your Mac: python3 n8n_patch.py
"""

import json, uuid, requests

N8N_URL = "http://fluffy:5678"
API_KEY  = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIwZjEyMWI3Mi01NjU2LTQzZTgtYTkyZS03YjA4YTI3NDIxZWYiLCJpc3MiOiJuOG4iLCJhdWQiOiJwdWJsaWMtYXBpIiwianRpIjoiZTllNTIzODYtMDdmNC00ZTNlLWE2NmYtZTc0NDEyN2I4MGMwIiwiaWF0IjoxNzc1NzUzMDUxfQ.8dGk6eryi9Gx-lwnycr2s656QU5qv7iqw4zx5UWFjfI"

HEADERS = {"X-N8N-API-KEY": API_KEY, "Content-Type": "application/json"}

def api(method, path, data=None):
    r = requests.request(method, f"{N8N_URL}/api/v1{path}",
                         headers=HEADERS, json=data, timeout=15)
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

def activate(wf_id):
    try:
        api("POST", f"/workflows/{wf_id}/activate")
        print("    activated ✓")
    except Exception as e:
        print(f"    activate manually in UI ({e})")

def get_workflow_ids():
    """Find existing workflow IDs by name."""
    wfs = api("GET", "/workflows?limit=20")["data"]
    return {w["name"]: w["id"] for w in wfs}

# ── Fix Workflow A: replace localFileTrigger with schedule-based scan ──────────
def fix_workflow_a(wf_id, cred_ids):
    print(f"\n── Fixing Workflow A (id: {wf_id}) ─────────────────────")

    qdrant_cred = {"qdrantApi": {"id": cred_ids["qdrant"], "name": "Qdrant CoachStack"}}
    ollama_cred = {"ollamaApi": {"id": cred_ids["ollama"], "name": "Ollama fluffy"}}

    # Run every 5 minutes — Code node will find unprocessed files
    trigger = node("Every 5 Minutes", "n8n-nodes-base.scheduleTrigger", {
        "rule": {"interval": [{"field": "minutes", "minutesInterval": 5}]}
    }, [240, 300])

    scan = node("Scan New Transcripts", "n8n-nodes-base.code", {
        "jsCode": r"""
const { readdirSync, existsSync, readFileSync } = require('fs');
const dir     = '/data/transcripts';
const logPath = '/data/training/processed_videos.json';

let processed = [];
if (existsSync(logPath)) {
  processed = JSON.parse(readFileSync(logPath)).processed || [];
}

const newFiles = readdirSync(dir)
  .filter(f => f.endsWith('.json'))
  .filter(f => !processed.includes(f.replace('.json', '')));

if (newFiles.length === 0) return [];   // nothing to do

return newFiles.map(f => ({ json: { filename: f, path: `${dir}/${f}` } }));
"""
    }, [480, 300], version=2)

    parse = node("Parse & Filter", "n8n-nodes-base.code", {
        "jsCode": r"""
const { readFileSync } = require('fs');
const raw = JSON.parse(readFileSync($input.first().json.path, 'utf8'));

if (['silent', 'entertainment'].includes(raw.content_type)) return [];

const fullText = raw.transcript.map(t => t.text).join(' ').replace(/\s+/g, ' ').trim();

return [{
  json: {
    fullText,
    video_id:     raw.video_id,
    player:       raw.player || 'unknown',
    title:        raw.title,
    channel:      raw.channel,
    deck:         (raw.deck || []).join(','),
    opponent_deck:(raw.opponent_deck || []).join(','),
    upload_date:  raw.upload_date,
    content_type: raw.content_type,
    result:       raw.result || 'unknown',
  }
}];
"""
    }, [720, 300], version=2)

    mark_processed = node("Mark Processed", "n8n-nodes-base.code", {
        "jsCode": r"""
const { writeFileSync, existsSync, readFileSync, mkdirSync } = require('fs');
mkdirSync('/data/training', { recursive: true });
const logPath = '/data/training/processed_videos.json';
const videoId = $('Parse & Filter').first().json.video_id;
let log = { processed: [] };
if (existsSync(logPath)) log = JSON.parse(readFileSync(logPath));
if (!log.processed.includes(videoId)) log.processed.push(videoId);
writeFileSync(logPath, JSON.stringify(log, null, 2));
return $input.all();
"""
    }, [960, 480], version=2)

    splitter = node("Recursive Splitter",
                    "@n8n/n8n-nodes-langchain.textSplitterRecursiveCharacterTextSplitter",
                    {"chunkSize": 600, "chunkOverlap": 100}, [1200, 520])

    loader = node("Data Loader",
                  "@n8n/n8n-nodes-langchain.documentDefaultDataLoader", {
                      "dataType": "json",
                      "jsonData": "={{ $json.fullText }}",
                      "metadata": {"metadataValues": [
                          {"name": "video_id",     "value": "={{ $json.video_id }}"},
                          {"name": "player",       "value": "={{ $json.player }}"},
                          {"name": "deck",         "value": "={{ $json.deck }}"},
                          {"name": "upload_date",  "value": "={{ $json.upload_date }}"},
                          {"name": "content_type", "value": "={{ $json.content_type }}"},
                      ]}
                  }, [1200, 380])

    embeddings = node("Embeddings Ollama",
                      "@n8n/n8n-nodes-langchain.embeddingsOllama",
                      {"model": "nomic-embed-text:latest"}, [1440, 520], creds=ollama_cred)

    qdrant_insert = node("Qdrant Insert",
                         "@n8n/n8n-nodes-langchain.vectorStoreQdrant", {
                             "mode": "insert",
                             "qdrantCollection": {
                                 "__rl": True, "value": "clash_royale_coaching", "mode": "id"
                             }
                         }, [1440, 300], creds=qdrant_cred)

    nodes = [trigger, scan, parse, mark_processed, splitter, loader, embeddings, qdrant_insert]

    connections = {
        trigger["name"]:      {"main":          [[{"node": scan["name"],          "type": "main",           "index": 0}]]},
        scan["name"]:         {"main":          [[{"node": parse["name"],         "type": "main",           "index": 0}]]},
        parse["name"]:        {"main":          [[{"node": qdrant_insert["name"], "type": "main",           "index": 0}],
                                                 [{"node": mark_processed["name"],"type": "main",           "index": 0}]]},
        loader["name"]:       {"ai_document":   [[{"node": qdrant_insert["name"], "type": "ai_document",    "index": 0}]]},
        embeddings["name"]:   {"ai_embedding":  [[{"node": qdrant_insert["name"], "type": "ai_embedding",   "index": 0}]]},
        splitter["name"]:     {"ai_textSplitter":[[{"node": loader["name"],       "type": "ai_textSplitter","index": 0}]]},
    }

    api("PUT", f"/workflows/{wf_id}", {
        "name": "A: Transcript Ingestion",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "staticData": None,
    })
    print(f"  ✓ Workflow A updated")
    activate(wf_id)


# ── Fix Workflow C: cron expression instead of complex weeks format ────────────
def fix_workflow_c(wf_id):
    print(f"\n── Fixing Workflow C (id: {wf_id}) ─────────────────────")

    # Use cron expression — simpler and more reliable
    trigger = node("Weekly Monday 3am", "n8n-nodes-base.scheduleTrigger", {
        "rule": {"interval": [{"field": "cronExpression", "expression": "0 3 * * 1"}]}
    }, [240, 300])

    fetch = node("Fetch CR API", "n8n-nodes-base.httpRequest", {
        "method": "GET",
        "url": "https://api.clashroyale.com/v1/cards",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Authorization", "value": "=Bearer {{ $vars.CR_API_KEY }}"},
                {"name": "Accept",        "value": "application/json"},
            ]
        },
        "options": {"timeout": 10000}
    }, [480, 300])

    process = node("Normalize & Write", "n8n-nodes-base.code", {
        "jsCode": r"""
const { writeFileSync, existsSync, readFileSync, copyFileSync, mkdirSync } = require('fs');
mkdirSync('/data/knowledge', { recursive: true });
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
    if (!p)                          changes.push({ type: 'NEW_CARD',      card: card.name });
    else if (p.elixir !== card.elixir) changes.push({ type: 'ELIXIR_CHANGE', card: card.name, from: p.elixir, to: card.elixir });
  }
}
writeFileSync(OUT, JSON.stringify(newCards, null, 2));
return [{ json: { total: newCards.length, changes, hasChanges: changes.length > 0 } }];
"""
    }, [720, 300], version=2)

    # Use a simple Switch/If on a boolean — avoids the conditions format issue
    check = node("Changes?", "n8n-nodes-base.if", {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
            "conditions": [{
                "id": nid(),
                "leftValue": "={{ $json.hasChanges }}",
                "rightValue": True,
                "operator": {"type": "boolean", "operation": "true", "singleValue": True}
            }],
            "combinator": "and"
        }
    }, [960, 300], version=2)

    log_changes = node("Log Changes", "n8n-nodes-base.code", {
        "jsCode": r"""
const { changes, total } = $input.first().json;
console.log(`Card DB updated: ${total} cards, ${changes.length} change(s)`);
changes.forEach(c => {
  if (c.type === 'NEW_CARD')       console.log(`  NEW CARD: ${c.card} — add to counters.json`);
  if (c.type === 'ELIXIR_CHANGE')  console.log(`  ELIXIR CHANGE: ${c.card} ${c.from} → ${c.to}`);
});
return $input.all();
"""
    }, [1200, 240], version=2)

    nodes = [trigger, fetch, process, check, log_changes]
    connections = {
        trigger["name"]:  {"main": [[{"node": fetch["name"],       "type": "main", "index": 0}]]},
        fetch["name"]:    {"main": [[{"node": process["name"],     "type": "main", "index": 0}]]},
        process["name"]:  {"main": [[{"node": check["name"],       "type": "main", "index": 0}]]},
        check["name"]:    {"main": [[{"node": log_changes["name"], "type": "main", "index": 0}], []]},
    }

    api("PUT", f"/workflows/{wf_id}", {
        "name": "C: Card Knowledge Updater",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "staticData": None,
    })
    print(f"  ✓ Workflow C updated")
    activate(wf_id)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("ClashCoach n8n Patch")
    print("=" * 50)

    ids = get_workflow_ids()
    print(f"Found workflows: {list(ids.keys())}")

    # Get credential IDs
    creds = {c["name"]: c["id"] for c in api("GET", "/credentials")["data"]}
    cred_ids = {
        "qdrant": creds.get("Qdrant CoachStack", ""),
        "ollama": creds.get("Ollama fluffy", ""),
    }

    if "A: Transcript Ingestion" in ids:
        fix_workflow_a(ids["A: Transcript Ingestion"], cred_ids)
    else:
        print("  Workflow A not found — re-run n8n_setup.py first")

    if "C: Card Knowledge Updater" in ids:
        fix_workflow_c(ids["C: Card Knowledge Updater"])
    else:
        print("  Workflow C not found — re-run n8n_setup.py first")

    print("\n" + "=" * 50)
    print("✓ Patch complete.")
    print("\nActive workflows:")
    for w in api("GET", "/workflows?limit=20")["data"]:
        status = "✓ active" if w["active"] else "  inactive"
        print(f"  {status}  {w['name']}")

if __name__ == "__main__":
    main()
