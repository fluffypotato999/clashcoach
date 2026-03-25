#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_ROOT/cloud_prototype/declaw-backend"
FRONTEND_DIR="$PROJECT_ROOT/cloud_prototype/declaw-frontend"
ENV_FILE="$SCRIPT_DIR/.env"

if [ ! -f "$ENV_FILE" ]; then
    echo "ERROR: .env file not found. Run ./setup.sh first"
    exit 1
fi

# Export env vars
set -a
source "$ENV_FILE"
set +a

# Override for local dev
export ALLOWED_ORIGINS="http://localhost:5173,http://localhost:3000"

# Function to cleanup on exit
cleanup() {
    echo ""
    echo "Shutting down..."
    kill $BACKEND_PID $FRONTEND_PID 2>/dev/null
    wait $BACKEND_PID $FRONTEND_PID 2>/dev/null
    echo "Done."
}
trap cleanup EXIT INT TERM

# Start Flask backend on port 8000
echo "Starting Flask backend on http://localhost:8000 ..."
cd "$BACKEND_DIR"
source venv/bin/activate
python -c "
from dotenv import load_dotenv
load_dotenv('$ENV_FILE')
from app import create_app
app = create_app()
app.run(host='0.0.0.0', port=8000, debug=True)
" &
BACKEND_PID=$!

# Wait for backend to be ready
sleep 2

# Start Vite dev server on port 5173
echo "Starting React frontend on http://localhost:5173 ..."
cd "$FRONTEND_DIR"

# Create local .env for Vite
cat > .env.local << ENVEOF
VITE_SUPABASE_URL=$VITE_SUPABASE_URL
VITE_SUPABASE_ANON_KEY=$VITE_SUPABASE_ANON_KEY
ENVEOF

npm run dev -- --host &
FRONTEND_PID=$!

echo ""
echo "============================================"
echo "  CoachRoyale Local Test Environment"
echo "============================================"
echo "  Frontend:  http://localhost:5173"
echo "  Backend:   http://localhost:8000"
echo "  Health:    http://localhost:8000/api/health"
echo "============================================"
echo ""
echo "Press Ctrl+C to stop all services"

# Wait for any child to exit
wait
