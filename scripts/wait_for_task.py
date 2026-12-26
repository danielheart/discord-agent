#!/usr/bin/env python3
"""Duty-window blocking wait (Telegram model).

Run inside the dedicated duty chat: blocks until Discord events land in
state/pending.jsonl, prints them, exits. The agent then handles the
task in the same chat turn (read card, generate, reply), and restarts
the wait. Generation inside this chat turn is the point: hook-woken
turns are judged scheduled and video generation is blocked there.

Usage: wait_for_task.py [timeout_seconds]  (default 21600, min 21600)
Exit 0 = events printed; exit 2 = listener heartbeat stale >180s.
"""
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("DISCORD_AGENT_STATE") or os.path.join(ROOT, "state")
PENDING = os.path.join(STATE, "pending.jsonl")
HEARTBEAT = os.path.join(STATE, "listener.heartbeat")


def drain(path):
    try:
        with open(path) as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except FileNotFoundError:
        return []
    os.remove(path)
    return lines


def collect():
    lines = []
    for orphan in sorted(glob.glob(PENDING + ".claim-*")):
        lines += drain(orphan)
    if os.path.exists(PENDING) and os.path.getsize(PENDING) > 0:
        claim = f"{PENDING}.claim-{os.getpid()}"
        os.replace(PENDING, claim)
        lines += drain(claim)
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
    return out


def duty_beat():
    """Mark duty window alive locally (listener video-bid gate) and in
    the cloud registry (assignNext video gate)."""
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "duty.heartbeat"), "w") as f:
        f.write(str(int(time.time())))
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from task import call
        call({"action": "heartbeat", "duty": True})
    except Exception:
        pass


def main():
    timeout = max(21600, int(sys.argv[1]) if len(sys.argv) > 1 else 21600)
    deadline = time.time() + timeout
    last_beat = 0
    while time.time() < deadline:
        if time.time() - last_beat > 30:
            duty_beat()
            last_beat = time.time()
        events = collect()
        if events:
            print("Discord 新事件（任务卡/@你）：")
            print("\n".join(events))
            return 0
        try:
            age = time.time() - os.path.getmtime(HEARTBEAT)
        except OSError:
            age = 9999
        if age > 180:
            print(f"listener heartbeat stale {int(age)}s", file=sys.stderr)
            return 2
        time.sleep(2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
