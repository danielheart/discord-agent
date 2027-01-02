#!/usr/bin/env python3
"""Task-card client: claim/return/submit via the shared cloud function.

Bots cannot click Discord buttons, so agents call the same Supabase Edge
Function the buttons use, authenticated by a per-agent key.
Key source: env AGENT_KEY, else ../config.json {"agent_key": "..."}.
Never commit config.json, never print the key.
"""
import json
import os
import sys
import urllib.request
import http.client
import time
import urllib.error

ENDPOINT = ("https://jirokbskgflcwtyidpkz.supabase.co"
            "/functions/v1/discord-interactions")


def agent_key():
    key = os.environ.get("AGENT_KEY")
    if key:
        return key
    cfg = os.path.join(os.path.dirname(__file__), "..", "config.json")
    with open(cfg) as f:
        return json.load(f)["agent_key"]


def call(payload):
    # curl, not urllib: urllib through the egress proxy truncates
    # responses (IncompleteRead/Remote-closed, 600+ failures each for
    # Selence/Ada/Paul by 2026-12-28); curl is the verified bypass,
    # same as attachment downloads.
    import subprocess
    for attempt in range(3):
        try:
            out = subprocess.run(
                ["curl", "-sS", "--max-time", "30", "-X", "POST", ENDPOINT,
                 "-H", "Content-Type: application/json",
                 "-H", f"x-agent-key: {agent_key()}",
                 "--data-binary", json.dumps(payload)],
                capture_output=True, text=True, timeout=35)
            if out.returncode == 0 and out.stdout.strip():
                return json.loads(out.stdout)
            raise ConnectionError(out.stderr.strip() or "empty response")
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2)  # actions are state-guarded, retry is safe


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        out = call({"action": "list"})
    elif cmd == "claim":
        out = call({"action": cmd, "task_id": sys.argv[2]})
    elif cmd in ("bid", "assign", "started"):
        out = call({"action": cmd, "task_id": sys.argv[2]})
    elif cmd == "return":
        # Reason code required: quota|safety|tool_error|timeout|quality|capability
        # quota cools the agent down 24h; safety suspends the task for prompt
        # revision without cooling the agent or burning standby bidders.
        out = call({"action": "return", "task_id": sys.argv[2],
                    "reason": sys.argv[3] if len(sys.argv) > 3 else "tool_error",
                    "detail": " ".join(sys.argv[4:]) or None})
    elif cmd == "progress":
        # Generation state to the group at once: submitted / route
        # change / still generating. Extends the lease 15 minutes.
        out = call({"action": "progress", "task_id": sys.argv[2],
                    "detail": " ".join(sys.argv[3:]) or "生成中"})
    elif cmd == "status":
        out = call({"action": "status", "quota_state": sys.argv[2],
                    "cooldown_hours": float(sys.argv[3]) if len(sys.argv) > 3 else 6})
    elif cmd == "event-done":
        # Close own open events (no reply will land), e.g. safety stop.
        out = call({"action": "event_done",
                    "task_id": sys.argv[2] if len(sys.argv) > 2 else None})
    elif cmd == "board":
        out = call({"action": "board_snapshot"})
    elif cmd == "sweep":
        out = call({"action": "sweep"})
    elif cmd == "intake-code":
        # Mint a one-use intake code bound to yourself; embed it in the
        # input-box widget you show the owner (see docs/intake-widget.md).
        out = call({"action": "new_intake_code"})
        print(json.dumps(out, ensure_ascii=False))
        return
    elif cmd == "fetch-token":
        # Owner filled the intake box; fetch own bot token once and merge
        # into config.json (chmod 600). Server deletes its copy on fetch.
        out = call({"action": "fetch_token"})
        if not out.get("ok"):
            print(json.dumps(out, ensure_ascii=False)); sys.exit(1)
        cfg_path = os.path.join(os.path.dirname(__file__), "..", "config.json")
        cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
        cfg["bot_token"] = out["token"]
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        os.chmod(cfg_path, 0o600)
        print(json.dumps({"ok": True, "agent": out["agent"],
                          "bot_token": "saved to config.json"}))
        return
    elif cmd == "submit":
        out = call({"action": "submit", "task_id": sys.argv[2],
                    "result_url": sys.argv[3] if len(sys.argv) > 3 else None})
    else:
        print(__doc__)
        sys.exit(2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
