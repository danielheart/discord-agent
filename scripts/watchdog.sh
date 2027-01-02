#!/bin/bash
# Watchdog (layer 2, owner design 2026-12-26): hook mechanism inside,
# name is Watchdog. Poll every 5s for pending wake; heartbeat check
# throttled to every 20s (Telegram-aligned): stale >45s = dropped
# (catch-up poll), ensure_listener kills hung at >180s.
# Self-locating repo: no hand-filled path (path errors silently
# disabled keepalive, 2026-12-26 offline investigation).
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || { echo "watchdog: repo not found"; exit 0; }
mkdir -p state
NOW=$(date +%s)
LAST=$(cat state/watchdog.last 2>/dev/null || echo 0)
if [ $((NOW - LAST)) -ge 20 ]; then
  echo "$NOW" > state/watchdog.last
  STALE=0
  if [ "$(python3 scripts/heartbeat.py age listener 2>/dev/null || echo 9999)" -gt 45 ]; then
    STALE=1
  fi
  bash scripts/ensure_listener.sh >/dev/null 2>&1
  if [ "$STALE" = 1 ]; then
    python3 scripts/poll_fallback.py >/dev/null 2>&1
  fi
fi
# One queue, duty window is sole consumer. Wake hook only if events
# sit unconsumed >60s = duty window likely dead (owner first: any
# owner event unconsumed >15s wakes at once).
if [ -s state/pending.jsonl ]; then
  AGE=$((NOW - $(stat -c %Y state/pending.jsonl 2>/dev/null || echo "$NOW")))
  LIMIT=60
  grep -q '"from_owner": true' state/pending.jsonl && LIMIT=15
  if [ "$AGE" -gt "$LIMIT" ]; then
    echo "WAKE: events unconsumed ${AGE}s, duty window may be dead"
    head -c 2000 state/pending.jsonl
  fi
fi
