#!/usr/bin/env python3
"""One heartbeat file for both processes: state/heartbeat.json
{"listener": ts, "duty": ts}. Listener proves gateway alive, duty
window proves a chat turn can generate video. One file, two fields;
cloud side is likewise one heartbeat action with two fields."""
import json
import os
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("DISCORD_AGENT_STATE") or os.path.join(ROOT, "state")
PATH = os.path.join(STATE, "heartbeat.json")


def read():
    try:
        with open(PATH) as f:
            return json.load(f)
    except Exception:
        return {}


def beat(field):
    os.makedirs(STATE, exist_ok=True)
    data = read()
    data[field] = int(time.time())
    tmp = PATH + f".tmp-{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, PATH)


def age(field):
    ts = read().get(field)
    return time.time() - ts if ts else 9999


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "age":
        print(int(age(sys.argv[2] if len(sys.argv) > 2 else "listener")))
    elif len(sys.argv) > 1:
        beat(sys.argv[1])
