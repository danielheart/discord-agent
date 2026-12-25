#!/usr/bin/env python3
"""Discord gateway listener: presence online + wake on task cards/mentions.

Token source: env DISCORD_BOT_TOKEN, else config.json "bot_token"
(gitignored, chmod 600). Gateway identify needs the raw token in the
payload, so a vault surrogate cannot be used here.
Relevant events append to state/pending.jsonl for the agent's hook/duty loop.
Requires: pip install websockets
"""
import asyncio
import json
import os
import re
import sys
import time

try:
    import websockets
except ImportError:
    sys.exit("pip install websockets first")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
PENDING = os.path.join(STATE, "pending.jsonl")
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
INTENTS = (1 << 0) | (1 << 9) | (1 << 12) | (1 << 15)
# GUILDS | GUILD_MESSAGES | DIRECT_MESSAGES | MESSAGE_CONTENT
OWNER_ID = "740105778232295485"  # danielheart: his messages always wake the agent


def token():
    tok = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not tok:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        tok = cfg.get("bot_token", "")
    tok = tok.removeprefix("Bot ").strip()
    if not tok:
        sys.exit("no bot token: set DISCORD_BOT_TOKEN or config.json bot_token")
    return tok


def record(event):
    os.makedirs(STATE, exist_ok=True)
    with open(PENDING, "a") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    print("pending:", event.get("task_id") or event.get("content", "")[:60], flush=True)


async def run():
    tok = token()
    seq = None
    session_id = None
    resume_url = None
    backoff = 2
    while True:
        url = resume_url or GATEWAY
        try:
            async with websockets.connect(url, max_size=2**22) as ws:
                hello = json.loads(await ws.recv())
                interval = hello["d"]["heartbeat_interval"] / 1000

                async def heartbeat():
                    while True:
                        await asyncio.sleep(interval)
                        await ws.send(json.dumps({"op": 1, "d": seq}))

                hb = asyncio.create_task(heartbeat())
                if session_id:
                    await ws.send(json.dumps({"op": 6, "d": {
                        "token": tok, "session_id": session_id, "seq": seq}}))
                else:
                    await ws.send(json.dumps({"op": 2, "d": {
                        "token": tok, "intents": INTENTS,
                        "properties": {"os": "linux", "browser": "discord-agent",
                                       "device": "discord-agent"},
                        "presence": {"status": "online", "afk": False}}}))
                my_id = None
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("s") is not None:
                        seq = msg["s"]
                    op, t, d = msg.get("op"), msg.get("t"), msg.get("d") or {}
                    if op == 1:
                        await ws.send(json.dumps({"op": 1, "d": seq}))
                    elif op == 7:  # reconnect
                        break
                    elif op == 9:  # invalid session
                        session_id = None
                        break
                    elif t == "READY":
                        my_id = d["user"]["id"]
                        session_id = d["session_id"]
                        resume_url = d.get("resume_gateway_url")
                        backoff = 2
                        print(f"online as {d['user']['username']}", flush=True)
                    elif t == "RESUMED":
                        print("resumed", flush=True)
                    elif t == "MESSAGE_CREATE":
                        author = d.get("author", {})
                        if author.get("id") == my_id:
                            continue
                        content = d.get("content", "")
                        texts = [i.get("content", "") for c in d.get("components", [])
                                 for i in c.get("components", []) if i.get("type") == 10]
                        blob = content + "\n" + "\n".join(texts)
                        task = re.search(r"TASK-[A-Za-z0-9-]+", blob)
                        mentioned = my_id and any(
                            u.get("id") == my_id for u in d.get("mentions", []))
                        is_dm = not d.get("guild_id")
                        from_owner = author.get("id") == OWNER_ID
                        # Wake for: task cards, mentions, DMs, owner's messages
                        # (normal conversation, not only tasks). Other bots'
                        # chatter without a mention does not wake (loop guard).
                        if task or mentioned or is_dm or from_owner:
                            record({"ts": int(time.time()),
                                    "channel_id": d.get("channel_id"),
                                    "message_id": d.get("id"),
                                    "author": author.get("username"),
                                    "task_id": task.group(0) if task else None,
                                    "mentioned": bool(mentioned),
                                    "dm": is_dm, "from_owner": from_owner,
                                    "content": content[:500]})
                hb.cancel()
        except Exception as e:  # network drop etc: reconnect with backoff
            print(f"gateway error: {e}; retry in {backoff}s", flush=True)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    asyncio.run(run())
