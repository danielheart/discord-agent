#!/usr/bin/env python3
"""Print guild roster online status from state/presence.json
(filled by the listener when presence_intent is enabled)."""
import json
import os
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTER = {
    "740105778232295485": "哥哥(danielheart)", "1585938462195060796": "Selence",
    "1582797114306596987": "TaskBoard", "1582797663374680258": "Sunny",
    "1585960190975672322": "Cosmo", "1585960837170864268": "Will",
    "1585961367423156294": "Lumi", "1585961851810746378": "Brio",
    "1585962314866237503": "Mia", "1585962795080618037": "Pistar",
    "1585963254126092320": "Milo", "1585963773317881909": "Novo",
    "1585964275615404172": "Paul", "1585964738624360520": "Pico",
    "1585965214279405570": "Ada",
}
path = os.path.join(ROOT, "state", "presence.json")
data = json.load(open(path)) if os.path.exists(path) else {}
now = int(time.time())
for uid, name in ROSTER.items():
    e = data.get(uid)
    if not e:
        print(f"{name}: offline（不在在线名单）")
    else:
        age = now - e.get("ts", now)
        print(f"{name}: {e.get('status')}（{age}s 前更新）")
