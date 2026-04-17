#!/usr/bin/env python3
"""
ClashCoach Pipeline Dashboard — FastAPI backend, port 4003.

Start:
    nohup python3 pipeline/dashboard/app.py > /tmp/dashboard.log 2>&1 &

Or use pipeline/dashboard/start_dashboard.sh which sets required env vars.
"""

import contextlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

DATA_DIR = Path("/data")
TRANSCRIPTS_DIR = DATA_DIR / "transcripts"
TRAINING_DIR = DATA_DIR / "training"
PAIRS_FILE = TRAINING_DIR / "coaching_pairs.jsonl"
PROCESSED_LOG = TRAINING_DIR / "processed_videos.json"
QUEUE_FILE = DATA_DIR / "ingest_queue.jsonl"
TRAINING_HISTORY = TRAINING_DIR / "training_history.jsonl"

N8N_BASE = "http://localhost:5678"
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")
QDRANT_BASE = "http://localhost:6333"
QDRANT_API_KEY = os.environ.get("QDRANT_API_KEY", "cr-coach-qdrant-key")
QDRANT_COLLECTION = "clash_royale_coaching"

PAGE_SIZE = 20
LOG_TAIL_LINES = 200
QDRANT_TIMEOUT_SECS = 5
N8N_TIMEOUT_SECS = 10

WORKFLOW_NAMES: dict[str, str] = {
    "A": "Transcript Embed",
    "B": "CoT Generator",
    "C": "Card Whitelist",
    "D": "Coaching Inference",
}
WORKFLOW_IDS: dict[str, str] = {
    "A": "4B8MGoNlK0EHVWNV",
    "B": "2wwclEcbGSHbibZu",
    "C": "FThBx3iVvmfoluBC",
    "D": "35c82OnOc9xTdlYX",
}

SCRIPT_DIR = Path(__file__).parent.parent  # pipeline/
FETCHER_PATH = Path("/home/fluffy/fetch_cr_videos.py")

PROCESS_DEFS: dict[str, dict] = {
    "watcher": {
        "label": "Watch & Train",
        "pattern": "watch_and_train.sh",
        "cmd": ["bash", str(SCRIPT_DIR / "watch_and_train.sh")],
        "log": "/tmp/watch_and_train.log",  # nosec B108
    },
    "fetcher": {
        "label": "Video Fetcher",
        "pattern": "fetch_cr_videos.py",
        "cmd": ["python3", str(FETCHER_PATH)],
        "log": "/tmp/fetch_cr_videos.log",  # nosec B108
    },
    "litellm_proxy": {
        "label": "LiteLLM Proxy",
        # Runs as systemd service litellm-proxy.service; file is /etc/litellm/litellm-proxy.py
        "pattern": "litellm-proxy.py",
        "cmd": ["sudo", "systemctl", "start", "litellm-proxy"],
        "stop_cmd": ["sudo", "systemctl", "stop", "litellm-proxy"],
        "log": "/tmp/litellm_proxy.log",  # nosec B108
    },
}

LOG_SOURCES: dict[str, str] = {
    "watcher": "/tmp/watch_and_train.log",  # nosec B108
    "fetcher": "/tmp/fetch_cr_videos.log",  # nosec B108
    "litellm_proxy": "/tmp/litellm_proxy.log",  # nosec B108
    "ingest": "/tmp/ingest_url.log",  # nosec B108
}

THINK_RE = re.compile(r"<think>(.*?)</think>\s*(.*)", re.DOTALL | re.IGNORECASE)

STATIC_DIR = Path(__file__).parent / "static"

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="ClashCoach Dashboard", docs_url=None, redoc_url=None)

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _n8n_request(method: str, path: str, body: dict | None = None) -> dict:
    url = f"{N8N_BASE}{path}"
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"X-N8N-API-KEY": N8N_API_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=N8N_TIMEOUT_SECS) as resp:  # nosec B310
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=exc.code, detail=exc.read().decode()) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _qdrant_vectors() -> int:
    url = f"{QDRANT_BASE}/collections/{QDRANT_COLLECTION}"
    req = urllib.request.Request(url, headers={"api-key": QDRANT_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=QDRANT_TIMEOUT_SECS) as resp:  # nosec B310
            data = json.loads(resp.read())
        result = data.get("result", {})
        # Qdrant uses points_count in newer versions, vectors_count in older
        return result.get("points_count") or result.get("vectors_count") or 0
    except Exception:  # noqa: BLE001
        return -1


def _process_pid(pattern: str) -> int | None:
    result = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, check=False)
    pids = [p for p in result.stdout.strip().split() if p.isdigit()]
    return int(pids[0]) if pids else None


def _parse_pair(raw: str) -> dict:
    try:
        data = json.loads(raw)
        convs = data.get("conversations", [])
        question = next((c["value"] for c in convs if c.get("from") == "human"), "")
        gpt_val = next((c["value"] for c in convs if c.get("from") == "gpt"), "")
        m = THINK_RE.search(gpt_val)
        think = m.group(1).strip() if m else ""
        answer = m.group(2).strip() if m else gpt_val
        return {"question": question, "think": think, "answer": answer}
    except Exception:  # noqa: BLE001
        return {"question": raw[:120], "think": "", "answer": ""}


def _read_pair_lines() -> list[str]:
    if not PAIRS_FILE.exists():
        return []
    return [ln for ln in PAIRS_FILE.read_text().splitlines() if ln.strip()]


def _write_pair_lines(lines: list[str]) -> None:
    tmp = PAIRS_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
    tmp.replace(PAIRS_FILE)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


@app.get("/api/metrics")
def get_metrics() -> dict:
    all_files = list(TRANSCRIPTS_DIR.glob("*.json")) if TRANSCRIPTS_DIR.exists() else []
    real_transcripts = [f for f in all_files if not f.stem.startswith("synthetic_")]
    synthetic_files = [f for f in all_files if f.stem.startswith("synthetic_")]

    processed_ids: list[str] = []
    if PROCESSED_LOG.exists():
        with contextlib.suppress(Exception):
            processed_ids = json.loads(PROCESSED_LOG.read_text()).get("processed", [])

    real_processed = sum(1 for v in processed_ids if not v.startswith("synthetic_"))

    training_runs = 0
    if TRAINING_HISTORY.exists():
        training_runs = sum(1 for ln in TRAINING_HISTORY.read_text().splitlines() if ln.strip())

    synthetic_details = []
    for f in sorted(synthetic_files, key=lambda x: x.stem):
        with contextlib.suppress(Exception):
            d = json.loads(f.read_text())
            segs = d.get("transcript") or d.get("segments") or []
            synthetic_details.append(
                {
                    "id": f.stem,
                    "title": d.get("title", f.stem),
                    "segments": len(segs),
                    "processed": f.stem in processed_ids,
                }
            )

    return {
        "transcripts_total": len(real_transcripts),
        "transcripts_processed": real_processed,
        "qdrant_vectors": _qdrant_vectors(),
        "training_pairs": len(_read_pair_lines()),
        "training_runs": training_runs,
        "synthetic_total": len(synthetic_files),
        "synthetic_processed": sum(1 for s in synthetic_details if s["processed"]),
        "synthetic_details": synthetic_details,
    }


# ---------------------------------------------------------------------------
# Processes
# ---------------------------------------------------------------------------


@app.get("/api/processes")
def get_processes() -> dict:
    return {
        name: {
            "label": defn["label"],
            "running": _process_pid(defn["pattern"]) is not None,
        }
        for name, defn in PROCESS_DEFS.items()
    }


@app.post("/api/processes/{name}/start")
def start_process(name: str) -> dict:
    if name not in PROCESS_DEFS:
        raise HTTPException(status_code=404, detail=f"Unknown process: {name}")
    defn = PROCESS_DEFS[name]
    if _process_pid(defn["pattern"]) is not None:
        return {"status": "already_running"}
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.local' / 'bin'}:{os.environ.get('PATH', '')}",
    }
    with Path(defn["log"]).open("a") as log_fh:
        subprocess.Popen(  # noqa: S603
            defn["cmd"],
            stdout=log_fh,
            stderr=log_fh,
            start_new_session=True,
            env=env,
        )
    return {"status": "started"}


@app.post("/api/processes/{name}/stop")
def stop_process(name: str) -> dict:
    if name not in PROCESS_DEFS:
        raise HTTPException(status_code=404, detail=f"Unknown process: {name}")
    defn = PROCESS_DEFS[name]
    stop_cmd = defn.get("stop_cmd", ["pkill", "-f", defn["pattern"]])
    result = subprocess.run(stop_cmd, capture_output=True, check=False)  # noqa: S603
    return {"status": "stopped" if result.returncode == 0 else "not_running"}


# ---------------------------------------------------------------------------
# n8n Workflows
# ---------------------------------------------------------------------------


@app.get("/api/workflows")
def get_workflows() -> dict:
    out: dict[str, dict] = {}
    for letter, wf_id in WORKFLOW_IDS.items():
        try:
            data = _n8n_request("GET", f"/api/v1/workflows/{wf_id}")
            out[letter] = {
                "id": wf_id,
                "name": WORKFLOW_NAMES.get(letter, letter),
                "active": data.get("active", False),
            }
        except HTTPException:
            out[letter] = {
                "id": wf_id,
                "name": WORKFLOW_NAMES.get(letter, letter),
                "active": None,
            }
    return out


@app.post("/api/workflows/{letter}/activate")
def activate_workflow(letter: str) -> dict:
    wf_id = WORKFLOW_IDS.get(letter.upper())
    if not wf_id:
        raise HTTPException(status_code=404, detail=f"Unknown workflow: {letter}")
    _n8n_request("POST", f"/api/v1/workflows/{wf_id}/activate")
    return {"status": "activated"}


@app.post("/api/workflows/{letter}/deactivate")
def deactivate_workflow(letter: str) -> dict:
    wf_id = WORKFLOW_IDS.get(letter.upper())
    if not wf_id:
        raise HTTPException(status_code=404, detail=f"Unknown workflow: {letter}")
    _n8n_request("POST", f"/api/v1/workflows/{wf_id}/deactivate")
    return {"status": "deactivated"}


# ---------------------------------------------------------------------------
# CoT Pairs
# ---------------------------------------------------------------------------


@app.get("/api/pairs")
def list_pairs(
    page: Annotated[int, Query(ge=1)] = 1,
    q: str = "",
) -> dict:
    lines = _read_pair_lines()
    if q:
        q_lower = q.lower()
        lines = [ln for ln in lines if q_lower in ln.lower()]
    total = len(lines)
    start = (page - 1) * PAGE_SIZE
    page_lines = lines[start : start + PAGE_SIZE]
    items = [{"index": start + i, **_parse_pair(ln)} for i, ln in enumerate(page_lines)]
    return {"total": total, "page": page, "page_size": PAGE_SIZE, "items": items}


class PairUpdate(BaseModel):
    question: str
    think: str
    answer: str


@app.put("/api/pairs/{index}")
def update_pair(index: int, body: PairUpdate) -> dict:
    lines = _read_pair_lines()
    if index < 0 or index >= len(lines):
        raise HTTPException(status_code=404, detail="Pair index out of range")
    lines[index] = json.dumps(
        {
            "conversations": [
                {"from": "human", "value": body.question.strip()},
                {
                    "from": "gpt",
                    "value": f"<think>\n{body.think.strip()}\n</think>\n{body.answer.strip()}",
                },
            ]
        }
    )
    _write_pair_lines(lines)
    return {"status": "updated", "index": index}


@app.delete("/api/pairs/{index}")
def delete_pair(index: int) -> dict:
    lines = _read_pair_lines()
    if index < 0 or index >= len(lines):
        raise HTTPException(status_code=404, detail="Pair index out of range")
    lines.pop(index)
    _write_pair_lines(lines)
    return {"status": "deleted", "remaining": len(lines)}


# ---------------------------------------------------------------------------
# Ingest Queue
# ---------------------------------------------------------------------------


class IngestRequest(BaseModel):
    url: str


@app.post("/api/ingest")
def add_to_queue(body: IngestRequest) -> dict:
    entry = {
        "id": str(uuid.uuid4()),
        "url": body.url,
        "status": "pending",
        "submitted_at": datetime.now(UTC).isoformat(),
        "video_id": "",
        "error": "",
    }
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with QUEUE_FILE.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")
    return {"status": "queued", "id": entry["id"]}


@app.get("/api/queue")
def get_queue() -> list:
    if not QUEUE_FILE.exists():
        return []
    entries = []
    for ln in QUEUE_FILE.read_text().splitlines():
        with contextlib.suppress(json.JSONDecodeError):
            entries.append(json.loads(ln))
    return sorted(entries, key=lambda e: e.get("submitted_at", ""), reverse=True)


# ---------------------------------------------------------------------------
# Training History
# ---------------------------------------------------------------------------


@app.get("/api/training-history")
def get_training_history() -> list:
    if not TRAINING_HISTORY.exists():
        return []
    entries = []
    for ln in TRAINING_HISTORY.read_text().splitlines():
        with contextlib.suppress(json.JSONDecodeError):
            entries.append(json.loads(ln))
    return list(reversed(entries))


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------


@app.get("/api/logs/{source}")
def get_log(source: str) -> dict:
    log_path_str = LOG_SOURCES.get(source)
    if not log_path_str:
        raise HTTPException(status_code=404, detail=f"Unknown log source: {source}")
    path = Path(log_path_str)
    if not path.exists():
        return {"lines": [], "source": source}
    all_lines = path.read_text(errors="replace").splitlines()
    return {"lines": all_lines[-LOG_TAIL_LINES:], "source": source}


# ---------------------------------------------------------------------------
# Static / SPA
# ---------------------------------------------------------------------------


@app.get("/")
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=4003, log_level="info")  # nosec B104
