#!/bin/bash
# Keepalive: exactly one listener, verified alive. Run from hook every 10s.
# Handles stale pid files, duplicate old listeners, and dead processes.
cd "$(dirname "$0")/.." || exit 1
mkdir -p state
# Only match the venv interpreter: a bare `python3 scripts/listener.py`
# also matches the old Telegram listener (same relative path in its repo),
# which made keepalive think Discord was already running (Paul, 2026-12-25).
PIDS=$(pgrep -f '^state/venv/bin/python scripts/listener.py$' || true)
COUNT=$(printf '%s\n' "$PIDS" | grep -c . || true)
if [ "$COUNT" -eq 1 ]; then
  echo "$PIDS" > state/listener.pid
  # heartbeat stale > 180s means gateway hung: kill+restart (Telegram-aligned)
  if [ -f state/listener.heartbeat ]; then
    AGE=$(( $(date +%s) - $(cat state/listener.heartbeat 2>/dev/null || echo 0) ))
    if [ "$AGE" -le 180 ]; then exit 0; fi
  else
    exit 0
  fi
fi
# zero, duplicates, or hung: kill all, start fresh
for p in $PIDS; do kill "$p" 2>/dev/null || true; done
sleep 2
for p in $PIDS; do kill -9 "$p" 2>/dev/null || true; done
rm -f state/listener.pid state/listener.heartbeat
PY=state/venv/bin/python
if [ ! -x "$PY" ]; then
  echo "no state/venv: run python3 -m venv state/venv && state/venv/bin/pip install websockets" >&2
  exit 1
fi
setsid nohup "$PY" scripts/listener.py >> state/listener.log 2>&1 &
echo $! > state/listener.pid
sleep 5
if kill -0 "$(cat state/listener.pid)" 2>/dev/null; then
  echo "listener online pid $(cat state/listener.pid)"
else
  echo "listener FAILED to start; see state/listener.log" >&2
  tail -5 state/listener.log >&2
  exit 1
fi
