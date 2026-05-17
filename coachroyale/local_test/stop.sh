#!/bin/bash
echo "Stopping CoachRoyale services..."
pkill -f "flask" 2>/dev/null || true
pkill -f "vite" 2>/dev/null || true
echo "Stopped."
