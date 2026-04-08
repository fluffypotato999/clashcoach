#!/usr/bin/env python3
"""
cr_mcp_server.py — Local SSH MCP Server for Clash Royale coaching infrastructure.

SECURITY MODEL:
  - Communicates exclusively via stdio (stdin/stdout). No network ports opened.
  - Perplexity launches this as a subprocess; all communication stays on-machine.
  - SSH connections only to explicitly whitelisted hosts.
  - Every command is logged to ~/Library/Logs/cr_mcp_server.log with timestamp.
  - Uses your existing system SSH keys — no credentials stored here.
  - No external network calls of any kind except the explicit SSH/local commands.
  - Full source is here. Read every line before running.

DEPENDENCIES:
  pip3 install mcp    # Anthropic's open-source MCP SDK only

REGISTRATION (add to ~/.config/perplexity/mcp_servers.json):
  {
    "cr-infra": {
      "command": "/usr/bin/python3",
      "args": ["/path/to/cr_mcp_server.py"]
    }
  }
"""

import asyncio
import subprocess
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import mcp.server.stdio
import mcp.types as types
from mcp.server import Server

# ─────────────────────────────────────────────────────────
# CONFIGURATION — edit these to match your setup
# ─────────────────────────────────────────────────────────

# Only these SSH targets are permitted. Any other host is rejected.
ALLOWED_HOSTS = [
    "fluffy",
    "fluffy.local",
    "fluffy@fluffy",
    "fluffy@fluffy.local",
    "100.81.153.11",           # fluffy Tailscale IP
    "clawbox@clawbox.local",   # clawbox via local DNS
    "clawbox@100.91.106.52",   # clawbox via Tailscale IP
]

# Commands containing any of these strings are blocked as a safety net.
# This is belt-and-suspenders — not a primary security mechanism.
BLOCKED_PATTERNS = [
    "rm -rf /",
    "rm -rf ~",
    "dd if=/dev/zero of=/dev/",
    "mkfs.",
    ":(){ :|:& };:",            # fork bomb
    "> /dev/sd",
    "chmod -R 000 /",
    "shutdown now",
    "reboot",                   # remove this if you want reboot capability
]

# Command timeout in seconds
SSH_TIMEOUT = 180
LOCAL_TIMEOUT = 60

# Log file — macOS standard log location
LOG_PATH = Path.home() / "Library" / "Logs" / "cr_mcp_server.log"

# ─────────────────────────────────────────────────────────
# LOGGING SETUP
# ─────────────────────────────────────────────────────────

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH),
        # NOTE: do NOT add StreamHandler here — stdout is reserved for MCP protocol
    ]
)
log = logging.getLogger("cr_mcp")

# ─────────────────────────────────────────────────────────
# SECURITY HELPERS
# ─────────────────────────────────────────────────────────

def host_is_allowed(host: str) -> bool:
    """Return True only if the target host is on the allowlist."""
    return host.strip() in ALLOWED_HOSTS


def command_is_safe(cmd: str) -> tuple[bool, str]:
    """
    Return (True, "") if command is safe, or (False, reason) if blocked.
    This catches accidental destructive commands — not an adversarial sandbox.
    """
    for pattern in BLOCKED_PATTERNS:
        if pattern in cmd:
            return False, f"Command contains blocked pattern: '{pattern}'"
    return True, ""


def run_subprocess(args: list[str], timeout: int) -> tuple[str, int]:
    """Run a subprocess and return (combined_output, returncode)."""
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = result.stdout
        if result.stderr:
            output += f"\n--- stderr ---\n{result.stderr}"
        return output, result.returncode
    except subprocess.TimeoutExpired:
        return f"ERROR: Command timed out after {timeout}s", 1
    except FileNotFoundError as e:
        return f"ERROR: {e}", 1


# ─────────────────────────────────────────────────────────
# MCP SERVER
# ─────────────────────────────────────────────────────────

server = Server("cr-infra")


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="ssh_command",
            description=(
                "Run a shell command on a remote machine via SSH. "
                "Only whitelisted hosts are permitted: fluffy and clawbox."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "host": {
                        "type": "string",
                        "description": (
                            "SSH target in user@host format. "
                            "Allowed values: fluffy, fluffy.local, "
                            "clawbox@clawbox.local, 100.81.153.11, 100.91.106.52"
                        ),
                    },
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute on the remote host.",
                    },
                },
                "required": ["host", "command"],
            },
        ),
        types.Tool(
            name="local_command",
            description=(
                "Run a shell command locally on this Mac. "
                "Use for local file operations, docker commands, or "
                "anything that should run on the Mac rather than a remote host."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute locally.",
                    },
                },
                "required": ["command"],
            },
        ),
        types.Tool(
            name="ssh_put_file",
            description=(
                "Write a string to a file on a remote host via SSH heredoc. "
                "Useful for creating config files, scripts, or YAML on remote machines."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "host": {
                        "type": "string",
                        "description": "SSH target (same allowlist as ssh_command).",
                    },
                    "remote_path": {
                        "type": "string",
                        "description": "Absolute path where the file should be written.",
                    },
                    "content": {
                        "type": "string",
                        "description": "File content to write.",
                    },
                    "sudo": {
                        "type": "boolean",
                        "description": "If true, write via sudo tee (for system paths).",
                        "default": False,
                    },
                },
                "required": ["host", "remote_path", "content"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(
    name: str, arguments: dict
) -> list[types.TextContent]:

    # ── ssh_command ──────────────────────────────────────
    if name == "ssh_command":
        host = arguments.get("host", "").strip()
        command = arguments.get("command", "").strip()

        log.info("ssh_command  host=%s  cmd=%s", host, command[:200])

        if not host_is_allowed(host):
            msg = f"BLOCKED: host '{host}' is not on the allowlist.\nAllowed: {ALLOWED_HOSTS}"
            log.warning("BLOCKED ssh_command to disallowed host: %s", host)
            return [types.TextContent(type="text", text=msg)]

        safe, reason = command_is_safe(command)
        if not safe:
            log.warning("BLOCKED ssh_command — unsafe pattern: %s", reason)
            return [types.TextContent(type="text", text=f"BLOCKED: {reason}")]

        output, rc = run_subprocess(
            ["ssh", "-o", "StrictHostKeyChecking=accept-new",
             "-o", "ConnectTimeout=10", host, command],
            timeout=SSH_TIMEOUT,
        )
        log.info("ssh_command  rc=%d  output_len=%d", rc, len(output))
        result = f"[exit {rc}]\n{output}" if output else f"[exit {rc}] (no output)"
        return [types.TextContent(type="text", text=result)]

    # ── local_command ────────────────────────────────────
    elif name == "local_command":
        command = arguments.get("command", "").strip()

        log.info("local_command  cmd=%s", command[:200])

        safe, reason = command_is_safe(command)
        if not safe:
            log.warning("BLOCKED local_command — unsafe pattern: %s", reason)
            return [types.TextContent(type="text", text=f"BLOCKED: {reason}")]

        output, rc = run_subprocess(
            ["/bin/bash", "-c", command],
            timeout=LOCAL_TIMEOUT,
        )
        log.info("local_command  rc=%d  output_len=%d", rc, len(output))
        result = f"[exit {rc}]\n{output}" if output else f"[exit {rc}] (no output)"
        return [types.TextContent(type="text", text=result)]

    # ── ssh_put_file ─────────────────────────────────────
    elif name == "ssh_put_file":
        host = arguments.get("host", "").strip()
        remote_path = arguments.get("remote_path", "").strip()
        content = arguments.get("content", "")
        use_sudo = arguments.get("sudo", False)

        log.info("ssh_put_file  host=%s  path=%s  sudo=%s  len=%d",
                 host, remote_path, use_sudo, len(content))

        if not host_is_allowed(host):
            msg = f"BLOCKED: host '{host}' is not on the allowlist."
            log.warning("BLOCKED ssh_put_file to disallowed host: %s", host)
            return [types.TextContent(type="text", text=msg)]

        # Write content via python3 on the remote — avoids heredoc quoting issues
        import json
        escaped = json.dumps(content)
        if use_sudo:
            remote_cmd = f"echo {escaped} | sudo tee {remote_path} > /dev/null && echo 'written'"
        else:
            remote_cmd = f"python3 -c \"import sys; open('{remote_path}','w').write(sys.stdin.read())\" << 'MCPEOF'\n{content}\nMCPEOF"
            # Simpler and more reliable: use python3 to write
            remote_cmd = (
                f"python3 -c \""
                f"import json,sys; "
                f"content = json.loads(sys.argv[1]); "
                f"open('{remote_path}', 'w').write(content); "
                f"print('Written:', '{remote_path}', len(content), 'bytes')\" "
                f"'{escaped}'"
            )

        safe, reason = command_is_safe(remote_path)
        if not safe:
            return [types.TextContent(type="text", text=f"BLOCKED: {reason}")]

        output, rc = run_subprocess(
            ["ssh", "-o", "StrictHostKeyChecking=accept-new",
             "-o", "ConnectTimeout=10", host, remote_cmd],
            timeout=SSH_TIMEOUT,
        )
        log.info("ssh_put_file  rc=%d", rc)
        result = f"[exit {rc}]\n{output}" if output else f"[exit {rc}] (no output)"
        return [types.TextContent(type="text", text=result)]

    else:
        return [types.TextContent(type="text", text=f"Unknown tool: {name}")]


# ─────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────

async def main():
    log.info("cr_mcp_server starting — allowed hosts: %s", ALLOWED_HOSTS)
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
