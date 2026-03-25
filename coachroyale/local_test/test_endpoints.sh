#!/bin/bash
echo "=== CoachRoyale Endpoint Smoke Test ==="
echo ""

BASE="http://localhost:8000"

# Health
echo -n "Health check... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$BASE/api/health")
[ "$STATUS" = "200" ] && echo "OK ($STATUS)" || echo "FAIL ($STATUS)"

# Config
echo -n "Config check... "
RESP=$(curl -s "$BASE/api/health")
echo "$RESP"

# Player lookup (will fail without valid API key, but tests the route)
echo -n "Player route... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$BASE/api/player/%23TEST")
echo "Status: $STATUS (503 expected without API key)"

# Cards
echo -n "Cards route... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$BASE/api/cards")
echo "Status: $STATUS"

# Payments checkout (will fail without LS key)
echo -n "Checkout route... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" -X POST -H "Content-Type: application/json" \
    -d '{"user_email":"test@test.com","user_id":"test-123"}' \
    "$BASE/api/payments/checkout")
echo "Status: $STATUS (503 expected without LS key)"

# CORS check
echo -n "CORS headers... "
CORS=$(curl -s -I -H "Origin: http://localhost:5173" "$BASE/api/health" | grep -i "access-control")
[ -n "$CORS" ] && echo "OK" || echo "Missing CORS headers"

echo ""
echo "=== Frontend ==="
echo -n "Vite dev server... "
STATUS=$(curl -s -o /dev/null -w "%{http_code}" "http://localhost:5173")
[ "$STATUS" = "200" ] && echo "OK ($STATUS)" || echo "FAIL ($STATUS)"

echo ""
echo "Done."
