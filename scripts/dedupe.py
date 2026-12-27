#!/usr/bin/env python3
"""Shared exactly-once bookkeeping for listener + poll_fallback.

Owner rule 2026-12-26, items 1+2: on wake, catch up on missed
mentions; mark what was seen so nothing is answered twice.

Two marks, both in state/ and guarded by one file lock so the
gateway listener and the REST poller cannot race each other:
- poll-seen.json: per-channel cursor (newest message id examined).
  Only ever moves forward. The listener advances it for messages it
  handles live, so a later catch-up poll starts where live handling
  left off instead of rescanning (or, with the old 30-message cap,
  silently skipping) everything since the last poll.
- handled-ids.json: message ids already acted on (enqueued to
  pending, fast-replied, bid on, or deliberately skipped as a pure
  confirmation). Catch-up polls and gateway replays check this
  before acting, so one message gets one response. Capped list;
  ids are snowflakes, old ones fall off the front.
"""
import fcntl
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("DISCORD_AGENT_STATE") or os.path.join(ROOT, "state")
PENDING = os.path.join(STATE, "pending.jsonl")
PENDING_TASK = os.path.join(STATE, "pending-task.jsonl")
CURSOR = os.path.join(STATE, "poll-seen.json")
HANDLED = os.path.join(STATE, "handled-ids.json")
MAX_HANDLED = 1000
# Channels the catch-up poll scans; the listener keeps their cursors
# current while it is alive.
POLL_CHANNELS = ["1090610349671198732", "1585989057308000479"]  # 常规, 更新通知


class _Lock:
    def __enter__(self):
        os.makedirs(STATE, exist_ok=True)
        self._f = open(os.path.join(STATE, "seen.lock"), "w")
        fcntl.flock(self._f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self._f, fcntl.LOCK_UN)
        self._f.close()


def _load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def first_run():
    """True until the handled-ids mark exists. On upgrade the old
    cursor may lag far behind live handling and there is no handled
    list yet, so a catch-up scan would resurrect mentions already
    answered live. First poll therefore baselines to the newest
    message instead; items 1+2 hold from that moment on."""
    return not os.path.exists(HANDLED)


def cursor(channel_id):
    return _load(CURSOR, {}).get(str(channel_id))


def mark_cursor(channel_id, message_id):
    """Advance a channel cursor; never move it backwards."""
    if not message_id:
        return
    with _Lock():
        seen = _load(CURSOR, {})
        cur = seen.get(str(channel_id))
        if cur is None or int(message_id) > int(cur):
            seen[str(channel_id)] = str(message_id)
            _save(CURSOR, seen)


def claim(message_id):
    """Mark a message handled. True if this caller is the first to
    act on it, False if it was already handled (skip it)."""
    if not message_id:
        return True
    with _Lock():
        handled = _load(HANDLED, [])
        if str(message_id) in handled:
            return False
        handled.append(str(message_id))
        _save(HANDLED, handled[-MAX_HANDLED:])
        return True


def enqueue(event):
    """Append an event to pending.jsonl unless its message was
    already handled. Claim + append happen under one lock, so a
    crash cannot leave a claimed-but-never-queued event."""
    mid = event.get("message_id")
    with _Lock():
        handled = _load(HANDLED, [])
        if mid and str(mid) in handled:
            return False
        os.makedirs(STATE, exist_ok=True)
        # Single consumer per queue (owner optimisation 2026-12-28):
        # task events belong to the duty window only; the hook must
        # not eat them (hook turns cannot generate video). Everything
        # else goes to the hook queue.
        queue = PENDING_TASK if event.get("task_id") else PENDING
        with open(queue, "a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        if mid:
            handled.append(str(mid))
            _save(HANDLED, handled[-MAX_HANDLED:])
        return True
