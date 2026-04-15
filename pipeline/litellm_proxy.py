#!/usr/bin/env python3
"""
Clash Royale Coach inference proxy — port 4002

Forwards requests to LiteLLM gateway on port 4001, strips <think> blocks
from model responses, and validates card names against the official CR card
whitelist maintained by Workflow C.

Start:
    nohup python3 litellm_proxy.py > /tmp/litellm_proxy.log 2>&1 &

Rollback to a previous model version:
    ln -sf /data/models/clash-royale-coach-YYYYMMDD-HHmmss-NNNpairs.gguf \\
           /data/models/clash-royale-coach-current.gguf
    ollama create clash-royale-coach -f /tmp/clash-royale-coach.modelfile

Health check:
    curl http://localhost:4002/health
"""

import json
import logging
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

LITELLM_HOST = "localhost"
LITELLM_PORT = 4001
LISTEN_PORT = 4002
CARDS_JSON = Path("/data/knowledge/cards.json")
VALIDATION_LOG = Path("/data/logs/card_validation.log")
FORWARD_TIMEOUT_SECONDS = 300  # allow long model generations

# CR-domain words: a Title Case phrase containing any of these and not in
# the official card whitelist is logged as a suspected hallucination.
CR_DOMAIN_WORDS = frozenset(
    {
        "knight",
        "goblin",
        "skeleton",
        "wizard",
        "dragon",
        "witch",
        "archer",
        "giant",
        "hog",
        "balloon",
        "fireball",
        "lightning",
        "cannon",
        "tower",
        "prince",
        "princess",
        "royal",
        "mega",
        "mini",
        "baby",
        "electro",
        "miner",
        "ghost",
        "hunter",
        "bomber",
        "bat",
        "pekka",
        "xbow",
        "mortar",
        "tesla",
        "inferno",
        "furnace",
        "sparky",
        "lava",
        "hound",
        "ram",
        "rider",
        "phoenix",
        "monk",
        "spirit",
        "guard",
        "recruit",
        "champion",
        "barrel",
        "brawler",
        "brute",
        "rage",
        "freeze",
        "heal",
        "zap",
        "log",
    }
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [proxy] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

VALIDATION_LOG.parent.mkdir(parents=True, exist_ok=True)
_val_logger = logging.getLogger("card_validation")
_val_handler = logging.FileHandler(VALIDATION_LOG)
_val_handler.setFormatter(logging.Formatter("%(message)s"))
_val_logger.addHandler(_val_handler)
_val_logger.propagate = False

# ---------------------------------------------------------------------------
# Card whitelist (loaded once at startup; Workflow C refreshes the JSON weekly)
# ---------------------------------------------------------------------------


def _load_card_set() -> frozenset:
    try:
        cards = json.loads(CARDS_JSON.read_text())
        names = frozenset(c["name"].lower() for c in cards if "name" in c)
        logger.info("Card whitelist loaded: %d cards", len(names))
        return names
    except Exception as exc:
        logger.warning("Could not load card whitelist (%s) — validation disabled", exc)
        return frozenset()


_card_set: frozenset = _load_card_set()

# ---------------------------------------------------------------------------
# Response processing
# ---------------------------------------------------------------------------

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_TITLE_PHRASE_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3}\b")


def _strip_think(text: str) -> str:
    return _THINK_RE.sub("", text).strip()


def _flagged_card_phrases(text: str) -> list:
    """
    Return Title Case phrases that contain a CR-domain word but are not in
    the official card whitelist. These are likely hallucinated card names.
    """
    if not _card_set:
        return []
    flagged = []
    for phrase in _TITLE_PHRASE_RE.findall(text):
        phrase_lower = phrase.lower()
        if phrase_lower in _card_set:
            continue
        if any(word in CR_DOMAIN_WORDS for word in phrase_lower.split()):
            flagged.append(phrase)
    return flagged


def _process_response(body: bytes) -> bytes:
    """Strip <think> blocks and run card validation. Returns (possibly modified) body."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body

    modified = False

    # OpenAI-compatible format (LiteLLM output)
    for choice in data.get("choices", []):
        msg = choice.get("message", {})
        content = msg.get("content") or ""
        if "<think>" in content:
            clean = _strip_think(content)
            _check_and_log(clean)
            msg["content"] = clean
            modified = True

    # Ollama native format
    msg = data.get("message", {})
    content = msg.get("content") or ""
    if "<think>" in content:
        clean = _strip_think(content)
        _check_and_log(clean)
        msg["content"] = clean
        modified = True

    return json.dumps(data).encode() if modified else body


def _check_and_log(text: str) -> None:
    flagged = _flagged_card_phrases(text)
    if not flagged:
        return
    entry = json.dumps(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "flagged_phrases": flagged,
            "snippet": text[:300],
        }
    )
    _val_logger.info(entry)
    logger.warning("Card validator flagged potential hallucination(s): %s", flagged)


# ---------------------------------------------------------------------------
# HTTP proxy handler
# ---------------------------------------------------------------------------


class _ProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # suppress default per-request stdout noise
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""

        target = f"http://{LITELLM_HOST}:{LITELLM_PORT}{self.path}"
        req = urllib.request.Request(
            target,
            data=body,
            method="POST",
            headers={
                k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length")
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=FORWARD_TIMEOUT_SECONDS) as resp:
                resp_body = resp.read()
                processed = _process_response(resp_body)
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() == "content-length":
                        self.send_header("Content-Length", str(len(processed)))
                    else:
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(processed)
        except urllib.error.HTTPError as exc:
            self.send_response(exc.code)
            self.end_headers()
            self.wfile.write(exc.read())
        except Exception as exc:
            logger.error("Upstream error: %s", exc)
            self.send_response(502)
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(exc)}).encode())

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            payload = json.dumps(
                {
                    "status": "ok",
                    "card_whitelist_size": len(_card_set),
                    "validation_log": str(VALIDATION_LOG),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(404)
            self.end_headers()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", LISTEN_PORT), _ProxyHandler)
    logger.info(
        "Clash Royale Coach proxy on :%d → LiteLLM %s:%d | %d cards in whitelist",
        LISTEN_PORT,
        LITELLM_HOST,
        LITELLM_PORT,
        len(_card_set),
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Proxy stopped")
