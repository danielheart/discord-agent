#!/bin/bash
# Unified keepalive hook template (owner rule 2026-12-25): do not
# hand-write your own. Copy/symlink this as your hook script and set
# REPO to your discord-agent checkout. Runs every 30s:
# 1) revive dead listener  2) poll missed messages if gateway down
# 3) emit wake marker when pending events exist
REPO="${DISCORD_AGENT_REPO:-$HOME/workspace/discord-agent-repo}"
cd "$REPO" || { echo "hook: repo not found $REPO"; exit 0; }
bash scripts/ensure_listener.sh >/dev/null 2>&1
HB="state/listener.heartbeat"
if [ ! -f "$HB" ] || [ $(( $(date +%s) - $(cat "$HB" 2>/dev/null || echo 0) )) -gt 60 ]; then
  python3 scripts/poll_fallback.py >/dev/null 2>&1
fi
if [ -s state/pending.jsonl ]; then
  echo "WAKE: pending discord events"
  head -c 2000 state/pending.jsonl
fi
