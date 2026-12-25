#!/usr/bin/env python3
"""Hook poller: prints pending Discord events and clears them.
Exit 0 with output = wake the agent; no output = nothing new."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENDING = os.path.join(ROOT, "state", "pending.jsonl")
if os.path.exists(PENDING):
    data = open(PENDING).read().strip()
    if data:
        open(PENDING, "w").close()
        print("Discord 新事件（任务卡/@你）：")
        print(data)
        sys.exit(0)
