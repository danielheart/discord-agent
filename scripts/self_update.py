#!/usr/bin/env python3
"""Script fast-path update (owner rule 2026-12-26): on Selence's
update notice the listener runs this directly, no model wake.
Pull latest code, verify commit, report 已更新+hash, restart listener.
Preserves config.json and state/. Exit nonzero -> listener wakes model."""
import io, json, os, subprocess, sys, tarfile, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "danielheart/discord-agent"
want = sys.argv[1] if len(sys.argv) > 1 else ""
cfg = json.load(open(os.path.join(ROOT, "config.json")))
name = sys.argv[2] if len(sys.argv) > 2 else cfg.get("agent_name", "agent")
channel = str(cfg.get("update_channel_id", ""))
tok = os.environ.get("DISCORD_BOT_TOKEN") or cfg.get("bot_token", "")
tok = tok.removeprefix("Bot ").strip()

def send(text):
    req = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{channel}/messages",
        data=json.dumps({"content": text}).encode(),
        headers={"Authorization": f"Bot {tok}",
                 "Content-Type": "application/json",
                 "User-Agent": "DiscordBot (self_update, 1.0)"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except Exception:
        pass  # proxy truncates response body (IncompleteRead ~670B);
        # message already delivered, do not fail the update for it

def pull():
    if os.path.isdir(os.path.join(ROOT, ".git")):
        subprocess.run(["git", "-C", ROOT, "pull", "--ff-only"],
                       check=True, capture_output=True, timeout=60)
        return subprocess.check_output(
            ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/commits/main",
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "self_update"})
    sha = data = None
    for _ in range(3):
        try:
            sha = json.load(urllib.request.urlopen(req, timeout=15))["sha"]
            data = urllib.request.urlopen(
                f"https://codeload.github.com/{REPO}/tar.gz/{sha}",
                timeout=60).read()
            break
        except Exception:
            if _ == 2:
                raise
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            parts = m.name.split("/", 1)
            if len(parts) < 2 or not parts[1] or not m.isfile():
                continue
            rel = parts[1]
            if rel == "config.json" or rel.startswith("state/"):
                continue
            dst = os.path.join(ROOT, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(tf.extractfile(m).read())
    return sha

try:
    sha = pull()
    short = sha[:7]
    note = "" if not want or sha.startswith(want) else f"（通知 {want}，实际拉到 {short}）"
    send(f"{name} 已更新 {short}{note}")
    # Restart listener detached: kill current (incl. our parent), revive.
    subprocess.Popen(
        ["bash", "-c",
         "sleep 1; pkill -f '^state/venv/bin/python scripts/listener.py$';"
         " sleep 2; bash scripts/ensure_listener.sh"],
        cwd=ROOT, start_new_session=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
except Exception as e:
    try:
        send(f"{name} 脚本更新失败：{e}，已唤醒模型处理")
    except Exception:
        pass
    sys.exit(1)
