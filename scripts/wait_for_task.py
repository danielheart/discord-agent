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
PENDING_TASK = os.path.join(STATE, "pending-task.jsonl")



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
    for queue in (PENDING_TASK, PENDING):
        for orphan in sorted(glob.glob(queue + ".claim-*")):
            lines += drain(orphan)
        if os.path.exists(queue) and os.path.getsize(queue) > 0:
            claim = f"{queue}.claim-{os.getpid()}"
            os.replace(queue, claim)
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


def _read_version():
    try:
        import subprocess
        v = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return v.stdout.strip() if v.returncode == 0 else ""
    except Exception:
        return ""


_VERSION = _read_version()
_last_cloud_beat = 0.0
_last_activity = None


def duty_beat():
    """Mark duty window alive locally (listener video-bid gate) and in
    the cloud registry (assignNext video gate). Piggybacks code version
    and state/activity.json ({"activity": ..., "activity_task": ...})
    for the coordination centre; both optional, script-only, no model."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import heartbeat as _hb
    _hb.beat("duty")
    payload = {"action": "heartbeat", "duty": True}
    if _VERSION:
        payload["version"] = _VERSION
    try:
        with open(os.path.join(STATE, "activity.json")) as f:
            act = json.load(f)
        if act.get("activity"):
            payload["activity"] = act["activity"]
            payload["activity_task"] = act.get("activity_task")
    except Exception:
        pass
    # Cloud report at most every 60s, or immediately on activity
    # change; duty_until lasts 120s so freshness margin stays 60s.
    # Local beat above still runs every 30s.
    global _last_cloud_beat, _last_activity
    act = payload.get("activity")
    if time.time() - _last_cloud_beat < 60 and act == _last_activity:
        return
    _last_cloud_beat = time.time()
    _last_activity = act
    try:
        from task import call
        call(payload)
    except Exception as e:
        print(f"duty_beat cloud report failed: {e}", file=sys.stderr, flush=True)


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
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import heartbeat as _hb
        age = _hb.age("listener")
        if age > 180:
            print(f"listener heartbeat stale {int(age)}s", file=sys.stderr)
            return 2
        time.sleep(2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
