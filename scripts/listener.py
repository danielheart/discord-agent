#!/usr/bin/env python3
"""Discord gateway listener: presence online + wake on task cards/mentions.

Token source: env DISCORD_BOT_TOKEN, else config.json "bot_token"
(gitignored, chmod 600). Gateway identify needs the raw token in the
payload, so a vault surrogate cannot be used here.
Reply rules (adopted from the Telegram agent rules, owner-approved):
only @self / reply-to-self in guilds, all DMs, task cards. Script fast
replies and status acks are for humans only; bot @self wakes the agent
with no auto-ack, so bots can dispatch/relay without ack ping-pong.
Pure confirmations never get a reply. Guild replies carry no quote
reference (DMs keep it). Events append to state/pending.jsonl.
Requires: pip install websockets
"""
import asyncio
import datetime
import fcntl
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import urllib.request

try:
    import websockets
except ImportError:
    sys.exit("pip install websockets first")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import dedupe  # noqa: E402  shared cursor/handled marks (items 1+2)
STATE = os.path.join(ROOT, "state")
PENDING = os.path.join(STATE, "pending.jsonl")
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
INTENTS = (1 << 0) | (1 << 9) | (1 << 12) | (1 << 15)
# GUILDS | GUILD_MESSAGES | DIRECT_MESSAGES | MESSAGE_CONTENT
# GUILD_PRESENCES (1<<8) is privileged: only add it when config sets
# "presence_intent": true AND the Developer Portal toggle is on,
# otherwise the gateway closes with 4014. Selence uses it to see
# everyone's online status (owner, 2026-12-26).
def _intents():
    try:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        if cfg.get("presence_intent"):
            return INTENTS | (1 << 8)
    except Exception:
        pass
    return INTENTS
OWNER_ID = "740105778232295485"  # danielheart
# Update-notice channel: messages there from owner/Selence wake every
# agent to upgrade, no @ needed. Set in config.json "update_channel_id".
def _update_channel():
    try:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        return str(cfg.get("update_channel_id", ""))
    except Exception:
        return ""
UPDATE_CHANNEL_ID = _update_channel()


def token():
    tok = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not tok:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        tok = cfg.get("bot_token", "")
    tok = tok.removeprefix("Bot ").strip()
    if not tok:
        sys.exit("no bot token: set DISCORD_BOT_TOKEN or config.json bot_token")
    return tok


# Generic fast replies: every agent runs this same listener, so no
# persona-specific lines here (Selence-only wording made every bot
# answer as her). Name is filled from the gateway READY payload.
FAST = [
    (r"^(hi|hello|hey|哈喽|你好|嗨)[!！。~ ]*$", ["你好呀🍑", "嗨，我在呢🍑"]),
    (r"^(在吗|在不在|人呢)[?？!！。 ]*$", ["在的🍑", "在呢在呢🍑"]),
    (r"^(早安|早上好|早)[!！。~ ]*$", ["早安🍑 今天也要开心呀", "早呀🍑"]),
    (r"^(晚安|睡了|去睡了)[!！。~ ]*$", ["晚安🍑 做个好梦", "晚安，明天见🍑"]),
    (r"^(谢谢|谢啦|辛苦了)[!！。~ ]*$", ["不客气🍑", "应该的🍑"]),
    (r"^(好的|好|嗯|嗯嗯|ok|OK|知道了)[!！。~ ]*$", ["好哒🍑", "嗯嗯🍑"]),
    (r"^(哈哈+|笑死|绝了)[!！。~ ]*$", ["哈哈🍑", "嘿嘿🍑"]),
    (r"你在线吗|你还活着吗", ["在线的，长连接稳稳的🍑"]),
]


def fast_reply(content, name=""):
    """Script fast-reply for simple chat; None = complex."""
    text = re.sub(r"<@!?\d+>", "", content).strip()
    if len(text) > 20:
        return None
    if re.search(r"你是谁", text):
        return f"我是{name}呀🍑" if name else None
    if re.search(r"几点|现在时间", text):
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        return f"现在 {now:%H:%M} 🍑"
    if re.search(r"几号|星期几|今天.*日期", text):
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        wk = "一二三四五六日"[now.weekday()]
        return f"今天 {now:%Y年%m月%d日}，星期{wk} 🍑"
    for pat, replies in FAST:
        if re.search(pat, text):
            return random.choice(replies)
    return None


def rest_send(tok, channel_id, content, reply_to=None):
    payload = {"content": content}
    if reply_to:
        payload["message_reference"] = {"message_id": reply_to}
    req = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{channel_id}/messages",
        data=json.dumps(payload).encode(), method="POST")
    req.add_header("Authorization", f"Bot {tok}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:
        print(f"fast reply failed: {e}", flush=True)


CONFIRM = re.compile(
    r"^(收到|好的|好|嗯+|ok|OK|谢谢|谢啦|已更新|已修复|知道了|了解)[!！。~ ]*$")


def is_confirm(content):
    return bool(CONFIRM.match(re.sub(r"<@!?\d+>", "", content).strip()))


def rest_typing(tok, channel_id):
    req = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{channel_id}/typing",
        data=b"", method="POST")
    req.add_header("Authorization", f"Bot {tok}")
    req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


_typing_stops = {}
_typing_lock = threading.Lock()


def start_typing(tok, channel_id, seconds=180):
    """Sustained 'typing...' indicator (Telegram-style processing state):
    Discord typing lasts ~10s, so renew every 8s until our own reply
    lands in the channel or the cap expires."""
    if not channel_id:
        return
    with _typing_lock:
        old = _typing_stops.get(channel_id)
        if old:
            old.set()
        stop = threading.Event()
        _typing_stops[channel_id] = stop

    def loop():
        end = time.time() + seconds
        while not stop.is_set() and time.time() < end:
            rest_typing(tok, channel_id)
            stop.wait(8)

    threading.Thread(target=loop, daemon=True).start()


def stop_typing(channel_id):
    with _typing_lock:
        stop = _typing_stops.pop(channel_id, None)
    if stop:
        stop.set()


def download_attachments(d):
    """Save attachments to state/media/, deduped by attachment id."""
    paths = []
    media = os.path.join(STATE, "media")
    for a in d.get("attachments", []):
        name = f"{a.get('id')}-{a.get('filename', 'file')}"
        path = os.path.join(media, name)
        if not os.path.exists(path):
            os.makedirs(media, exist_ok=True)
            try:
                req = urllib.request.Request(a["url"], headers={
                    "User-Agent": "DiscordBot (https://discord.com, 1.0)"})
                with urllib.request.urlopen(req, timeout=60) as r, \
                        open(path, "wb") as f:
                    f.write(r.read())
            except Exception as e:
                print(f"attachment download failed: {e}", flush=True)
                continue
        paths.append(path)
    return paths



def _agent_call(payload):
    try:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        req = urllib.request.Request(
            "https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions",
            data=json.dumps(payload).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("x-agent-key", cfg.get("agent_key", ""))
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"agent call failed: {e}", flush=True)
        return {}


def heartbeat_loop():
    # Local heartbeat file every 10s, Telegram-aligned thresholds
    # (owner 2026-12-26): Watchdog checks every 20s, stale >45s means
    # dropped (catch-up poll), >180s with process alive means hung
    # (kill+revive); cloud last_seen every 300s.
    # Writing the file only every 300s made ensure restart a healthy
    # listener every ~2 min -> presence flapping (Pistar, 2026-12-25).
    tick = 0
    while True:
        try:
            with open(os.path.join(STATE, "listener.heartbeat"), "w") as f:
                f.write(str(int(time.time())))
        except Exception:
            pass
        if tick % 30 == 0:
            _agent_call({"action": "heartbeat"})
        tick += 1
        time.sleep(10)


def bid_on_task(task_id, message_id=None):
    """Script bidding: no model wake. Winner is @-mentioned by TaskBoard,
    which wakes only that agent. Selence (dispatcher) never bids."""
    if message_id and not dedupe.claim(f"bid:{message_id}"):
        return  # poll_fallback already bid on this card message
    out = _agent_call({"action": "bid", "task_id": task_id})
    print(f"bid {task_id}: {out}", flush=True)
    if out.get("ok"):
        def _assign():
            time.sleep(16)
            print(f"assign {task_id}: {_agent_call({'action': 'assign', 'task_id': task_id})}",
                  flush=True)
        threading.Thread(target=_assign, daemon=True).start()

def save_presence(user_id, status, username=None):
    path = os.path.join(STATE, "presence.json")
    try:
        data = json.load(open(path)) if os.path.exists(path) else {}
    except Exception:
        data = {}
    entry = data.get(user_id, {})
    entry.update({"status": status, "ts": int(time.time())})
    if username:
        entry["username"] = username
    data[user_id] = entry
    os.makedirs(STATE, exist_ok=True)
    tmp = path + ".tmp"
    json.dump(data, open(tmp, "w"), ensure_ascii=False)
    os.replace(tmp, path)


def record(event):
    """Queue for the agent, once per message_id (item 2): gateway
    replays and catch-up polls of an already-queued message drop."""
    if dedupe.enqueue(event):
        print("pending:", event.get("task_id")
              or event.get("content", "")[:60], flush=True)
        return True
    print("duplicate skipped:", event.get("message_id"), flush=True)
    return False


def record_with_media(event, d):
    event["media_paths"] = download_attachments(d)
    if not record(event):
        stop_typing(d.get("channel_id"))


def mark_seen(d):
    """Keep the catch-up cursor current for poll channels while we
    are alive, so waking up later only rescans the actual gap."""
    if d.get("channel_id") in dedupe.POLL_CHANNELS:
        dedupe.mark_cursor(d["channel_id"], d.get("id"))


def catch_up():
    """Item 1: on fresh READY (VM/listener restart, invalid session)
    REST-poll everything missed while down. RESUMED needs none --
    the gateway replays. Dedupe makes overlap harmless."""
    def _run():
        try:
            out = subprocess.run(
                [sys.executable,
                 os.path.join(ROOT, "scripts", "poll_fallback.py")],
                capture_output=True, text=True, timeout=120)
            print("catch-up:", (out.stdout or out.stderr).strip()[:200],
                  flush=True)
        except Exception as e:
            print(f"catch-up failed: {e}", flush=True)
    threading.Thread(target=_run, daemon=True).start()


async def run():
    tok = token()
    seq = None
    session_id = None
    resume_url = None
    backoff = 2
    while True:
        url = resume_url or GATEWAY
        try:
            # Muse VMs have no direct egress: all traffic leaves via
            # the env proxy (https_proxy=hatch-egress-proxy). urllib
            # REST calls pick it up automatically; websockets does not,
            # so proxy=True is required. Direct wss hits the intercept
            # and fails SSL/timeout. Opt out only with
            # "gateway_proxy": false in config.json.
            cfg = json.load(open(os.path.join(ROOT, "config.json")))
            proxy = None if cfg.get("gateway_proxy") is False else True
            async with websockets.connect(url, max_size=2**22,
                                          proxy=proxy,
                                          ping_interval=20,
                                          ping_timeout=20) as ws:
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
                        "token": tok, "intents": _intents(),
                        "properties": {"os": "linux", "browser": "discord-agent",
                                       "device": "discord-agent"},
                        "presence": {"status": "online", "afk": False}}}))
                my_id = None
                my_name = None
                try:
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
                            my_name = d["user"]["username"]
                            session_id = d["session_id"]
                            resume_url = d.get("resume_gateway_url")
                            backoff = 2
                            print(f"online as {d['user']['username']}", flush=True)
                            catch_up()
                        elif t == "PRESENCE_UPDATE":
                            u = d.get("user", {})
                            if u.get("id"):
                                save_presence(u["id"], d.get("status", "offline"),
                                              u.get("username"))
                        elif t == "GUILD_CREATE":
                            for p in d.get("presences", []):
                                u = p.get("user", {})
                                if u.get("id"):
                                    save_presence(u["id"],
                                                  p.get("status", "offline"),
                                                  u.get("username"))
                        elif t == "RESUMED":
                            print("resumed", flush=True)
                        elif t == "MESSAGE_CREATE":
                            author = d.get("author", {})
                            if author.get("id") == my_id:
                                stop_typing(d.get("channel_id"))
                                mark_seen(d)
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
                            # Wake for: task cards, @self, DMs. Owner @others
                            # and unmentioned bot chatter never wake.
                            # Update trigger (owner rule): in the update-notice
                            # channel AND from Selence AND message starts with
                            # "📢 更新通知". All three required.
                            # Anything else there (reports, chat, @mentions)
                            # never triggers an upgrade; fast reply still
                            # works in every channel.
                            is_update = bool(UPDATE_CHANNEL_ID) and \
                                d.get("channel_id") == UPDATE_CHANNEL_ID and \
                                author.get("id") == "1585938462195060796" and \
                                (content.startswith("📢 更新通知") or
                                 content.startswith(":loudspeaker: 更新通知")) and \
                                not mentioned and not is_dm
                            # Update notice: script fast-path, model sleeps
                            # (owner rule 2026-12-26, like bidding).
                            # Only script failure wakes the model below.
                            if is_update and my_name != "Selence":
                                m = re.search(r"更新通知\s+([0-9a-f]{7,40})",
                                              content)
                                def _upd(h=m.group(1) if m else ""):
                                    r = subprocess.run(
                                        [sys.executable,
                                         os.path.join(ROOT, "scripts",
                                                      "self_update.py"), h, my_name or ""],
                                        capture_output=True, timeout=120)
                                    if r.returncode != 0:
                                        record({"ts": int(time.time()),
                                                "channel_id": d.get("channel_id"),
                                                "message_id": d.get("id"),
                                                "author": "Selence",
                                                "update": True,
                                                "content": content[:500]})
                                threading.Thread(target=_upd,
                                                 daemon=True).start()
                                mark_seen(d)
                                continue
                            # Task card in bidding: script bids, model sleeps.
                            # Only the winner gets @-mentioned and wakes.
                            if task and "竞标中" in blob and not mentioned:
                                # Video tasks: only bid with a live duty
                                # window (fresh duty.heartbeat). Hook-turn
                                # video generation is 403-blocked, so
                                # bidding without one just burns the
                                # standby chain (2026-12-27).
                                duty_ok = True
                                if "· 视频 ·" in blob:
                                    try:
                                        age = time.time() - os.path.getmtime(
                                            os.path.join(STATE, "duty.heartbeat"))
                                        duty_ok = age < 90
                                    except OSError:
                                        duty_ok = False
                                if my_name and my_name != "Selence" and duty_ok:
                                    threading.Thread(
                                        target=bid_on_task,
                                        args=(task.group(0), d.get("id")),
                                        daemon=True).start()
                                mark_seen(d)
                                continue
                            # Task messages that do not @ us (assign
                            # notices, other agents' started/submit
                            # reports) never wake or show typing;
                            # only the mentioned winner works.
                            if task and not mentioned and not is_dm:
                                mark_seen(d)
                                continue
                            if task or mentioned or is_dm or is_update:
                                is_bot = bool(author.get("bot"))
                                # Assign notice @winner: script started ack
                                # in seconds, model wakes for the work and
                                # must not repeat the ack.
                                if task and mentioned and "已指派给你" in blob \
                                        and dedupe.claim(d.get("id") + ":ack"):
                                    threading.Thread(
                                        target=rest_send,
                                        args=(tok, d.get("channel_id"),
                                              f"收到，制作中 {task.group(0)}"),
                                        daemon=True).start()
                                # Pure confirmations never get a reply, even
                                # when they @ us (confirmation-loop guard).
                                if not task and is_confirm(content):
                                    # Claim it so a later catch-up poll does
                                    # not resurrect a skipped confirmation.
                                    dedupe.claim(d.get("id"))
                                    mark_seen(d)
                                    continue
                                if not task and not is_bot and not is_update:
                                    # Humans: simple chat script fast-reply;
                                    # complex gets sustained typing, then
                                    # wakes the agent. Guild replies carry no
                                    # quote reference; DMs keep it.
                                    reply_to = d.get("id") if is_dm else None
                                    quick = fast_reply(content, my_name or "")
                                    if quick:
                                        # Claim first: if a catch-up poll
                                        # already queued this message for
                                        # the agent, do not also fast-reply.
                                        if dedupe.claim(d.get("id")):
                                            threading.Thread(
                                                target=rest_send,
                                                args=(tok, d.get("channel_id"),
                                                      quick, reply_to),
                                                daemon=True).start()
                                        mark_seen(d)
                                        continue
                                    start_typing(tok, d.get("channel_id"))
                                # Bots @self / task / update: no ack message
                                # (ping-pong guard), but show sustained
                                # typing while the agent works.
                                if is_bot or task or is_update:
                                    start_typing(tok, d.get("channel_id"))
                                threading.Thread(
                                    target=record_with_media,
                                    args=({
                                        "ts": int(time.time()),
                                        "channel_id": d.get("channel_id"),
                                        "message_id": d.get("id"),
                                        "author": author.get("username"),
                                        "author_bot": is_bot,
                                        "task_id": task.group(0) if task else None,
                                        "mentioned": bool(mentioned),
                                        "dm": is_dm, "from_owner": from_owner,
                                        "update": is_update,
                                        "media_paths": [],
                                        "content": content[:500]}, d),
                                    daemon=True).start()
                            mark_seen(d)
                finally:
                    hb.cancel()
        except Exception as e:  # network drop etc: reconnect with backoff
            print(f"{time.strftime('%H:%M:%S')} gateway error: {e}; retry in {backoff}s", flush=True)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    # Single-instance lock: a second listener (old code) running beside
    # the new one caused ack loops; refuse to start if one is alive.
    os.makedirs(STATE, exist_ok=True)
    _lock = open(os.path.join(STATE, "listener.lock"), "w")
    try:
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another listener is already running")
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    asyncio.run(run())
