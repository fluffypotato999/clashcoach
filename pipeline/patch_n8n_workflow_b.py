#!/usr/bin/env python3
"""
Push the updated 'Format JSONL' node code to n8n Workflow B via the n8n API.

Run on fluffy:
    python3 pipeline/patch_n8n_workflow_b.py

The n8n API key is read from the N8N_API_KEY environment variable.
To set it for this session:
    export N8N_API_KEY="<key from memory>"
    python3 pipeline/patch_n8n_workflow_b.py
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

N8N_BASE = "http://localhost:5678"
WORKFLOW_ID = "2wwclEcbGSHbibZu"
TARGET_NODE_NAME = "Format JSONL"
JS_FILE = Path(__file__).parent / "n8n_workflow_b_format_jsonl.js"

# Fields the n8n PUT endpoint accepts — extra fields from GET (createdAt, id, etc.) cause 400
ALLOWED_PUT_FIELDS = {"name", "nodes", "connections", "settings", "staticData"}


def api_request(method: str, path: str, body: dict | None = None) -> dict:
    api_key = os.environ.get("N8N_API_KEY", "")
    if not api_key:
        print("ERROR: N8N_API_KEY environment variable not set", file=sys.stderr)
        sys.exit(1)

    url = f"{N8N_BASE}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "X-N8N-API-KEY": api_key,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()
        print(f"HTTP {exc.code} from n8n: {detail}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    new_code = JS_FILE.read_text()
    print(f"Loaded JS from {JS_FILE} ({len(new_code)} chars)")

    # Fetch current workflow
    print(f"Fetching workflow {WORKFLOW_ID}...")
    workflow = api_request("GET", f"/api/v1/workflows/{WORKFLOW_ID}")

    # Find the target node
    nodes = workflow.get("nodes", [])
    node = next((n for n in nodes if n.get("name") == TARGET_NODE_NAME), None)
    if node is None:
        names = [n.get("name") for n in nodes]
        print(
            f"ERROR: node '{TARGET_NODE_NAME}' not found. Available nodes: {names}", file=sys.stderr
        )
        sys.exit(1)

    old_code = node.get("parameters", {}).get("jsCode", "")
    print(f"Found node '{TARGET_NODE_NAME}' (current code: {len(old_code)} chars)")

    # Patch the node
    node["parameters"]["jsCode"] = new_code

    # Build PUT body — strip fields n8n rejects
    put_body = {k: v for k, v in workflow.items() if k in ALLOWED_PUT_FIELDS}

    print("Pushing updated workflow...")
    api_request("PUT", f"/api/v1/workflows/{WORKFLOW_ID}", put_body)
    print(f"Done — '{TARGET_NODE_NAME}' node updated successfully.")
    print("Activate the workflow in the n8n UI if it was paused.")


if __name__ == "__main__":
    main()
