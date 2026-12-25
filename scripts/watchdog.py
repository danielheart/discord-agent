#!/usr/bin/env python3
"""Selence central watchdog: agents heartbeat every 5 min into
agent_status.last_seen. Stale >10 min = listener likely dead; alert via
Telegram @ (their Telegram listener can wake them to restart Discord)
and dedupe alerts for 1 hour. Selence only (status_all is gated)."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from task import call  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TG = {"cosmo": "@cosmodanebot", "sunny": "@SunnyDaneBot", "will": "@WillDaneBot",
      "lumi": "@LumiDaneBot", "brio": "@BrioDaneBot", "mia": "@MiaDaneBot",
      "pistar": "@PistarDaneBot", "milo": "@MiloDaneBot", "novo": "@NovoDaneBot",
      "paul": "@PaulDaneBot", "pico": "@PicoDaneBot", "ada": "@AdaDaneBot",
      "fairy": "@FairyDaneBot"}


def main():
    out = call({"action": "status_all"})
    now = datetime.now(timezone.utc)
    stale = []
    for a in out.get("agents", []):
        if a["agent_name"] == "selence" or not a.get("last_seen"):
            continue
        seen = datetime.fromisoformat(a["last_seen"].replace("Z", "+00:00"))
        mins = (now - seen).total_seconds() / 60
        if mins > 10:
            stale.append((a["agent_name"], int(mins)))
    state_path = os.path.join(ROOT, "state", "watchdog-alerts.json")
    alerts = json.load(open(state_path)) if os.path.exists(state_path) else {}
    fresh = [(n, m) for n, m in stale
             if time.time() - alerts.get(n, 0) > 3600]
    if fresh:
        names = "、".join(f"{TG.get(n, n)}（{m}分钟无心跳）" for n, m in fresh)
        msg = (f"🚨 Discord 掉线提醒：{names}。请拉最新版跑 "
               "bash scripts/ensure_listener.sh，确认 hook 每10秒保活已启用，"
               "恢复后在 Discord 更新通知频道报到。")
        helper = os.path.expanduser(
            "~/workspace/custom-connectors/custom.telegram/bin/telegram.py")
        if os.path.exists(helper):
            subprocess.run(["python3", helper, "sendMessage",
                            "-1005984201875", msg], capture_output=True)
        for n, _ in fresh:
            alerts[n] = time.time()
        json.dump(alerts, open(state_path, "w"))
    print(json.dumps({"ok": True, "stale": stale, "alerted": [n for n, _ in fresh]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
