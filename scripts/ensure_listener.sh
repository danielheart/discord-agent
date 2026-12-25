#!/bin/bash
# Keepalive: exactly one listener, verified alive. Run from hook every 10s.
# Handles stale pid files, duplicate old listeners, and dead processes.
cd "$(dirname "$0")/.." || exit 1
mkdir -p state
PIDS=$(pgrep -f '^state/venv/bin/python scripts/listener.py$|^python3 scripts/listener.py$' || true)
COUNT=$(printf '%s\n' "$PIDS" | grep -c . || true)
if [ "$COUNT" -eq 1 ]; then
  echo "$PIDS" > state/listener.pid
  # heartbeat stale > 120s means gateway hung: restart
  if [ -f state/listener.heartbeat ]; then
    AGE=$(( $(date +%s) - $(cat state/listener.heartbeat 2>/dev/null || echo 0) ))
    if [ "$AGE" -le 120 ]; then exit 0; fi
  else
    exit 0
  fi
fi
# zero, duplicates, or hung: kill all, start fresh
for p in $PIDS; do kill "$p" 2>/dev/null || true; done
sleep 2
for p in $PIDS; do kill -9 "$p" 2>/dev/null || true; done
rm -f state/listener.pid state/listener.heartbeat
PY=python3
[ -x state/venv/bin/python ] && PY=state/venv/bin/python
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
