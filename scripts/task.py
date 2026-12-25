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
    req = urllib.request.Request(
        ENDPOINT, data=json.dumps(payload).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("x-agent-key", agent_key())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(e.read().decode("utf-8", "replace"))
        sys.exit(1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        out = call({"action": "list"})
    elif cmd in ("claim", "return"):
        out = call({"action": cmd, "task_id": sys.argv[2]})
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
