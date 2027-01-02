#!/usr/bin/env python3
"""Catch-up poll (owner rule 2026-12-26, items 1+2).

When the gateway listener was down (VM paused/restarted, gateway
dropped), REST-poll the channels for everything after the saved
per-channel cursor and enqueue missed @self / update notices /
task-card bids into state/pending.jsonl.

Unlike the old version this pages with after=<cursor> until caught
up, so a long sleep with >30 new messages no longer skips the
older missed mentions. The cursor only advances after the events
are queued, and dedupe.enqueue drops anything already handled
live, so re-running this is always safe and never double-answers.

Triggers: hook.sh when the listener heartbeat is stale, and the
listener itself on every fresh READY (wake-up catch-up).
"""
import json
import os
import sys
import re
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from discord import call, DiscordError  # noqa: E402
import dedupe  # noqa: E402

CHANNELS = dedupe.POLL_CHANNELS
SELENCE_ID = "1585938462195060796"
TASKBOARD_ID = "1582797114306596987"
OWNER_ID = "740105778232295485"
PAGE = 100
MAX_PAGES = 20  # 2000 messages per channel per catch-up, plenty


CONFIRM = re.compile(
    r"^(收到|好的|好|嗯+|ok|OK|谢谢|谢啦|已更新|已修复|知道了|了解)[!！。~ ]*$")


def safe_call(method, path):
    """One channel failing (403/deleted) must not kill the scan."""
    try:
        return call(method, path)
    except DiscordError as e:
        print(f"poll {path}: {e}", flush=True)
        return None


def fetch_after(channel_id, cursor):
    """All messages after cursor, oldest first, paging until done."""
    msgs, after = [], cursor
    for _ in range(MAX_PAGES):
        batch = safe_call("GET", f"/channels/{channel_id}/messages"
                                 f"?limit={PAGE}&after={after}")
        if not batch:
            break
        batch.sort(key=lambda m: int(m["id"]))
        msgs.extend(batch)
        after = batch[-1]["id"]
        if len(batch) < PAGE:
            break
    return msgs


def main():
    me = call("GET", "/users/@me")
    my_id, my_name = me["id"], me["username"]
    if dedupe.first_run():
        # Upgrade/fresh install: baseline both cursors at the newest
        # message and start the handled list empty (see dedupe).
        for ch in CHANNELS:
            latest = safe_call("GET", f"/channels/{ch}/messages?limit=1")
            if latest:
                dedupe.mark_cursor(ch, latest[0]["id"])
        dedupe.claim("baseline")
        print(json.dumps({"ok": True, "agent": my_name, "new": 0,
                          "baseline": True}))
        return
    new = 0
    for ch in CHANNELS:
        cur = dedupe.cursor(ch)
        if not cur:
            latest = safe_call("GET", f"/channels/{ch}/messages?limit=1")
            if latest:
                dedupe.mark_cursor(ch, latest[0]["id"])
            continue
        msgs = fetch_after(ch, cur)
        for m in msgs:
            author = m.get("author", {})
            if author.get("id") == my_id:
                continue
            content = m.get("content", "")
            mention_ids = [u.get("id") for u in m.get("mentions", [])]
            mentioned = my_id in mention_ids
            # Owner routing, same as listener (2027-01-02): @who acts,
            # reply-ping author does not when someone else is @ed;
            # reply with no @: replied author acts; @everyone: all act.
            if author.get("id") == OWNER_ID:
                ref = (m.get("referenced_message") or {})
                ref_author = (ref.get("author") or {}).get("id")
                if m.get("mention_everyone"):
                    mentioned = True
                elif ref_author and ref_author in mention_ids \
                        and len(mention_ids) > 1:
                    mentioned = my_id in mention_ids and my_id != ref_author
                elif ref_author and not mention_ids:
                    mentioned = my_id == ref_author
            # Task card seen via poll: bid too, so a dead gateway
            # does not lose the 15s bidding window. claim() keeps a
            # re-poll from bidding twice on the same card message.
            if author.get("id") == TASKBOARD_ID and my_name != "Selence":
                blob = json.dumps(m, ensure_ascii=False)
                tids = set(re.findall(r"TASK-[A-Z0-9][A-Z0-9-]*", blob))
                if tids and "竞标中" in blob and dedupe.claim(f"bid:{m['id']}"):
                    for tid in tids:
                        try:
                            from task import call as task_call
                            task_call({"action": "bid", "task_id": tid})
                        except Exception:
                            pass
                # No continue: a card that @s us (we won) must still
                # enqueue below and wake the agent.
            is_update = (ch == CHANNELS[1]
                         and author.get("id") == SELENCE_ID
                         and content.startswith("📢 更新通知"))
            if mentioned or is_update:
                if not is_update and CONFIRM.match(
                        re.sub(r"<@!?\d+>", "", content).strip()):
                    dedupe.claim(m["id"])
                    continue
                blob = json.dumps(m, ensure_ascii=False)
                task = re.search(r"TASK-[A-Z0-9][A-Z0-9-]*", blob)
                if dedupe.enqueue({
                        "ts": int(time.time()), "channel_id": ch,
                        "message_id": m["id"],
                        "author": author.get("username"),
                        "author_bot": bool(author.get("bot")),
                        "task_id": task.group(0) if task else None,
                        "mentioned": mentioned,
                        "dm": False,
                        "from_owner": author.get("id") == OWNER_ID,
                        "update": is_update,
                        "media_paths": [a.get("url") for a in
                                        m.get("attachments", [])],
                        "content": content[:500],
                        "via": "poll_fallback"}):
                    new += 1
        # Cursor last: if we died mid-scan, the next poll rescans
        # from the old cursor and dedupe drops what already queued.
        if msgs:
            dedupe.mark_cursor(ch, msgs[-1]["id"])
    print(json.dumps({"ok": True, "agent": my_name, "new": new}))


if __name__ == "__main__":
    main()
