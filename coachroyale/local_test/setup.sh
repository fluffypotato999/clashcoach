#!/bin/bash
set -e

echo "=== CoachRoyale Local Test Setup ==="

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_ROOT/cloud_prototype/declaw-backend"
FRONTEND_DIR="$PROJECT_ROOT/cloud_prototype/declaw-frontend"

# Check prerequisites
command -v python3 >/dev/null 2>&1 || { echo "Python 3 required"; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Node.js required"; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "npm required"; exit 1; }

# Create .env if not exists
if [ ! -f "$SCRIPT_DIR/.env" ]; then
    cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
    echo "Created .env from template — edit it with your API keys"
fi

# Setup Python venv + install deps
echo "Setting up Python backend..."
cd "$BACKEND_DIR"
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi
source venv/bin/activate
pip install -q -r requirements.txt
pip install -q gunicorn python-dotenv

# Setup frontend
echo "Setting up React frontend..."
cd "$FRONTEND_DIR"
npm install --silent

echo ""
echo "=== Setup Complete ==="
echo "1. Edit local_test/.env with your API keys"
echo "2. Run: cd local_test && ./start.sh"
