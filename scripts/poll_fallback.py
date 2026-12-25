#!/usr/bin/env python3
"""Polling fallback: when the gateway listener is down (heartbeat stale),
REST-poll channels for missed @self / update notices / task cards and
append them to state/pending.jsonl so the hook wakes the agent.
Run from the keepalive hook; cheap and idempotent via last-seen ids."""
import json
import os
import sys
import re
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from discord import call  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
CHANNELS = ["1090610349671198732", "1585989057308000479"]  # 常规, 更新通知
SELENCE_ID = "1585938462195060796"


def main():
    os.makedirs(STATE, exist_ok=True)
    seen_path = os.path.join(STATE, "poll-seen.json")
    seen = json.load(open(seen_path)) if os.path.exists(seen_path) else {}
    me = call("GET", "/users/@me")
    my_id, my_name = me["id"], me["username"]
    new_events = []
    for ch in CHANNELS:
        msgs = call("GET", f"/channels/{ch}/messages?limit=30")
        if not msgs:
            continue
        latest = msgs[0]["id"]
        last = seen.get(ch)
        seen[ch] = latest
        if not last:
            continue  # first run: baseline only, no backlog flood
        for m in reversed(msgs):
            if int(m["id"]) <= int(last):
                continue
            author = m.get("author", {})
            if author.get("id") == my_id:
                continue
            content = m.get("content", "")
            mentioned = any(u.get("id") == my_id for u in m.get("mentions", []))
            # task card seen via poll: bid too, so a dead gateway
            # does not lose the 15s bidding window
            if author.get("id") == "1582797114306596987" and my_name != "Selence":
                blob = json.dumps(m, ensure_ascii=False)
                for tid in set(re.findall(r"TASK-[A-Z0-9][A-Z0-9-]*", blob)):
                    try:
                        from task import call as task_call
                        task_call({"action": "bid", "task_id": tid})
                    except Exception:
                        pass
            is_update = (ch == CHANNELS[1] and author.get("id") == SELENCE_ID
                         and content.startswith("📢 更新通知"))
            if mentioned or is_update:
                new_events.append({
                    "ts": int(time.time()), "channel_id": ch,
                    "message_id": m["id"], "author": author.get("username"),
                    "author_bot": bool(author.get("bot")),
                    "task_id": None, "mentioned": mentioned, "dm": False,
                    "from_owner": author.get("id") == "740105778232295485",
                    "update": is_update, "media_paths": [],
                    "content": content[:500], "via": "poll_fallback",
                })
    json.dump(seen, open(seen_path, "w"))
    if new_events:
        with open(os.path.join(STATE, "pending.jsonl"), "a") as f:
            for e in new_events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(json.dumps({"ok": True, "agent": my_name, "new": len(new_events)}))


if __name__ == "__main__":
    main()
