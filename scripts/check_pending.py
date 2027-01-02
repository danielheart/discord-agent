#!/usr/bin/env python3
"""Hook poller: prints pending Discord events WITHOUT clearing them
(duty window is the sole consumer; hook only reports a stuck queue).
Exit 0 with output = wake the agent; no output = nothing new.

The queue file is claimed by rename, not read-then-truncate, so an
event appended while we are reading lands in a fresh pending.jsonl
instead of being wiped unseen (owner rule 2026-12-26, item 1).
Leftover claim files from a crashed run are recovered first.
Duplicate message_ids within the batch are printed once (item 2).
"""
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("DISCORD_AGENT_STATE") or os.path.join(ROOT, "state")
PENDING = os.path.join(STATE, "pending.jsonl")


def drain(path):
    try:
        with open(path) as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except FileNotFoundError:
        return []
    os.remove(path)
    return lines


lines = []
for orphan in sorted(glob.glob(PENDING + ".claim-*")):
    lines += [ln.strip() for ln in open(orphan) if ln.strip()]
if os.path.exists(PENDING):
    lines += [ln.strip() for ln in open(PENDING) if ln.strip()]

seen, out = set(), []
for ln in lines:
    try:
        mid = json.loads(ln).get("message_id")
    except Exception:
        mid = None
    if mid and mid in seen:
        continue
    if mid:
        seen.add(mid)
    out.append(ln)

if out:
    print("Discord 新事件（任务卡/@你）：")
    print("\n".join(out))
