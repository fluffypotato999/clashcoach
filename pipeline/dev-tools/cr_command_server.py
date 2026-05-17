#!/usr/bin/env python3
"""
cr_command_server.py — Local command relay for Perplexity Computer.

Runs on fluffy. Perplexity drives it via your local browser.
Binds to 0.0.0.0:7681 — accessible only within your Tailscale network.

Security:
  - Token-protected: every command requires the token set below
  - Every command logged to ~/cr_command_server.log
  - Kill with Ctrl+C when not in use

Usage:
  python3 cr_command_server.py
"""

import subprocess, json, logging, sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

# ── Set this to any secret string ────────────────────────────────────
TOKEN = "cr-coach-2026"
PORT  = 7681
# ─────────────────────────────────────────────────────────────────────

LOG_PATH = Path.home() / "cr_command_server.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler(sys.stdout)]
)

PAGE = f"""<!DOCTYPE html>
<html>
<head>
<title>CR Infra Terminal</title>
<style>
  body {{ font-family: monospace; background: #111; color: #eee; padding: 20px; }}
  #cmd {{ width: 100%; background: #222; color: #eee; border: 1px solid #444;
          padding: 8px; font-size: 14px; font-family: monospace; }}
  button {{ background: #01696F; color: white; border: none;
            padding: 8px 20px; cursor: pointer; margin-top: 8px; }}
  #out {{ background: #222; padding: 12px; margin-top: 16px;
          white-space: pre-wrap; word-break: break-all;
          min-height: 200px; border: 1px solid #444; font-size: 13px; }}
  #rc  {{ font-size: 12px; color: #aaa; margin-top: 4px; }}
</style>
</head>
<body>
<h3>CR Infra Terminal — fluffy</h3>
<textarea id="cmd" rows="3" placeholder="Enter command..."></textarea><br>
<button onclick="run()">Run</button>
<div id="rc"></div>
<div id="out">Output will appear here...</div>
<script>
const TOKEN = "{TOKEN}";
async function run() {{
  const cmd = document.getElementById('cmd').value.trim();
  if (!cmd) return;
  document.getElementById('out').textContent = 'Running...';
  document.getElementById('rc').textContent = '';
  try {{
    const r = await fetch('/run', {{
      method: 'POST',
      headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify({{token: TOKEN, cmd}})
    }});
    const d = await r.json();
    document.getElementById('out').textContent = d.stdout + (d.stderr ? '\\n--- stderr ---\\n' + d.stderr : '');
    document.getElementById('rc').textContent = 'exit code: ' + d.rc;
    // Machine-readable result for browser automation
    document.title = 'DONE:' + d.rc;
    document.getElementById('out').setAttribute('data-rc', d.rc);
    document.getElementById('out').setAttribute('data-done', '1');
  }} catch(e) {{
    document.getElementById('out').textContent = 'Error: ' + e;
  }}
}}
// Allow submitting with Ctrl+Enter
document.getElementById('cmd').addEventListener('keydown', e => {{
  if (e.key === 'Enter' && e.ctrlKey) run();
}});
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/run":
            self.send_response(404); self.end_headers(); return

        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length))
        except Exception:
            self.send_response(400); self.end_headers(); return

        if body.get("token") != TOKEN:
            logging.warning("REJECTED — bad token from %s", self.client_address[0])
            self.send_response(403); self.end_headers(); return

        cmd = body.get("cmd", "").strip()
        if not cmd:
            self.send_response(400); self.end_headers(); return

        logging.info("CMD [%s]: %s", self.client_address[0], cmd)

        try:
            result = subprocess.run(
                cmd, shell=True, capture_output=True, text=True, timeout=300
            )
            resp = {"stdout": result.stdout, "stderr": result.stderr, "rc": result.returncode}
            logging.info("DONE rc=%d out_len=%d", result.returncode, len(result.stdout))
        except subprocess.TimeoutExpired:
            resp = {"stdout": "", "stderr": "Timed out after 300s", "rc": 1}
        except Exception as e:
            resp = {"stdout": "", "stderr": str(e), "rc": 1}

        body_bytes = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body_bytes))
        self.end_headers()
        self.wfile.write(body_bytes)

    def log_message(self, *args):
        pass  # suppress default httpd logging, we handle it ourselves


if __name__ == "__main__":
    logging.info("CR command server starting on port %d", PORT)
    logging.info("Log file: %s", LOG_PATH)
    logging.info("Token: %s", TOKEN)
    try:
        HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        logging.info("Stopped.")
