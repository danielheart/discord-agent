#!/bin/bash
# Keepalive: start listener if not running. Run from cron/hook every few minutes.
cd "$(dirname "$0")/.." || exit 1
mkdir -p state
if [ -f state/listener.pid ] && kill -0 "$(cat state/listener.pid)" 2>/dev/null; then
  exit 0
fi
PY=python3
[ -x state/venv/bin/python ] && PY=state/venv/bin/python
setsid nohup "$PY" scripts/listener.py >> state/listener.log 2>&1 &
echo $! > state/listener.pid
