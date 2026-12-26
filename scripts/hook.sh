#!/bin/bash
# Unified keepalive hook template (owner rule 2026-12-25): do not
# hand-write your own. Copy/symlink this as your hook script and set
# REPO to your discord-agent checkout. Runs every 5s (owner rule 2026-12-26, Telegram-style fast response):
# 1) revive dead listener  2) catch-up poll for missed @/updates
# 3) emit wake marker when pending events exist
REPO="${DISCORD_AGENT_REPO:-$HOME/workspace/discord-agent-repo}"
cd "$REPO" || { echo "hook: repo not found $REPO"; exit 0; }
# Judge staleness BEFORE reviving: ensure_listener restarts the
# listener, whose fresh heartbeat would otherwise mask the gap and
# skip the catch-up poll for exactly the messages missed while down
# (owner rule 2026-12-26, item 1). Poll is dedupe-safe, and the
# listener also polls itself on READY, so overlap is harmless.
HB="state/listener.heartbeat"
STALE=0
if [ ! -f "$HB" ] || [ $(( $(date +%s) - $(cat "$HB" 2>/dev/null || echo 0) )) -gt 60 ]; then
  STALE=1
fi
bash scripts/ensure_listener.sh >/dev/null 2>&1
if [ "$STALE" = 1 ]; then
  python3 scripts/poll_fallback.py >/dev/null 2>&1
fi
if [ -s state/pending.jsonl ]; then
  echo "WAKE: pending discord events"
  head -c 2000 state/pending.jsonl
fi
