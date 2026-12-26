#!/bin/bash
# Layer 3 self-check, run by the 5-minute cron (runtime-managed, so it
# wakes itself after environment restart). Revives the listener and
# reports one status line; cron stays silent on OK.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || { echo "FAIL repo not found"; exit 1; }
BEFORE=$(pgrep -f '^state/venv/bin/python scripts/listener.py$' | head -1)
bash scripts/ensure_listener.sh >/dev/null 2>&1
AFTER=$(pgrep -f '^state/venv/bin/python scripts/listener.py$' | head -1)
HB_AGE=$(( $(date +%s) - $(cat state/listener.heartbeat 2>/dev/null || echo 0) ))
if [ -z "$AFTER" ]; then echo "FAIL listener not running"; exit 1; fi
if [ "$BEFORE" = "$AFTER" ] && [ "$HB_AGE" -le 45 ]; then
  echo "OK listener pid $AFTER heartbeat ${HB_AGE}s"
else
  echo "RECOVERED listener pid $AFTER (was ${BEFORE:-none}) heartbeat ${HB_AGE}s"
fi
