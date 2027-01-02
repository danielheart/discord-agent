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


# Fast replies, unified for every agent (owner rule 2026-12-27):
# default copy is neutral, no persona wording in shared code. An agent
# who wants own wording sets config.json "fast_replies" overrides by
# category (list of replies, or template string for who/time/date with
# {name}/{time}/{date}); never patch this file locally, so updates
# never conflict.
FAST = [
    ("greeting", r"^(hi|hello|hey|哈喽|你好|嗨)[!！。~ ]*$", ["你好呀", "嗨，我在呢"]),
    ("present", r"^(在吗|在不在|人呢)[?？!！。 ]*$", ["在的", "在呢在呢"]),
    ("morning", r"^(早安|早上好|早)[!！。~ ]*$", ["早安，今天也要开心呀", "早呀"]),
    ("night", r"^(晚安|睡了|去睡了)[!！。~ ]*$", ["晚安，做个好梦", "晚安，明天见"]),
    ("thanks", r"^(谢谢|谢啦|辛苦了)[!！。~ ]*$", ["不客气", "应该的"]),
    ("ok", r"^(好的|好|嗯|嗯嗯|ok|OK|知道了)[!！。~ ]*$", ["好哒", "嗯嗯"]),
    ("laugh", r"^(哈哈+|笑死|绝了)[!！。~ ]*$", ["哈哈", "嘿嘿"]),
    ("online", r"你在线吗|你还活着吗", ["在线的，长连接稳稳的"]),
]
FAST_TEMPLATES = {"who": "我是{name}呀", "time": "现在 {time}", "date": "今天 {date}"}


def _fast_overrides():
    try:
        cfg = json.load(open(os.path.join(ROOT, "config.json")))
        return cfg.get("fast_replies") or {}
    except Exception:
        return {}


def fast_reply(content, name=""):
    """Script fast-reply for simple chat; None = complex."""
    text = re.sub(r"<@!?\d+>", "", content).strip()
    if len(text) > 20:
        return None
    ov = _fast_overrides()
    if re.search(r"你是谁", text):
        return ov.get("who", FAST_TEMPLATES["who"]).format(name=name) if name else None
    if re.search(r"几点|现在时间", text):
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        return ov.get("time", FAST_TEMPLATES["time"]).format(time=f"{now:%H:%M}")
    if re.search(r"几号|星期几|今天.*日期", text):
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
        wk = "一二三四五六日"[now.weekday()]
        return ov.get("date", FAST_TEMPLATES["date"]).format(
            date=f"{now:%Y年%m月%d日}，星期{wk}")
    for cat, pat, replies in FAST:
        if re.search(pat, text):
            return random.choice(ov.get(cat) or replies)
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


def rest_react(tok, channel_id, message_id, emoji="👌"):
    """Reaction ack instead of a message (owner, 2026-12-28): the
    assign notice gets a 👌 from the winner, no channel noise."""
    import urllib.parse
    q = urllib.parse.quote(emoji)
    req = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{channel_id}"
        f"/messages/{message_id}/reactions/{q}/@me",
        data=b"", method="PUT")
    req.add_header("Authorization", f"Bot {tok}")
    req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:
        print(f"react failed: {e}", flush=True)


def update_receipt(tok, channel_id, message_id):
    """Alive receipt on an update notice (owner, 2027-01-02): wait a
    human beat, look at what others already reacted, then either join
    the crowd or pick your own from the pool. First one sets the tone,
    the rest riff on it -- not 50 identical 👀 at the same second."""
    import time as _time
    _time.sleep(random.uniform(0.5, 6))
    existing = []
    try:
        req = urllib.request.Request(
            f"https://discord.com/api/v10/channels/{channel_id}"
            f"/messages/{message_id}", method="GET")
        req.add_header("Authorization", f"Bot {tok}")
        req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
        msg = json.loads(urllib.request.urlopen(req, timeout=10).read())
        existing = [r["emoji"]["name"] for r in msg.get("reactions", [])
                    if r.get("count", 0) > 0]
    except Exception:
        pass
    pool = ["🚀", "🍑", "🫡", "🐣", "✨", "📥", "🆙"]
    if existing and random.random() < 0.55:
        emoji = random.choice(existing)
    else:
        emoji = random.choice(pool)
    rest_react(tok, channel_id, message_id, emoji)


# Typing while the agent thinks (owner, 2026-12-30): 👀 is only a
# receipt, never a substitute for a substantive reply. For a human
# message that wakes the agent, keep "typing…" lit (Discord expires
# it after ~10s, so refresh every 8s) until our own reply lands in
# that channel; 3-min cap — a safety-blocked wake never replies, so
# typing must die on its own instead of hanging (owner, 2026-12-31).
# Pure confirmations / fast replies / bots never light it.
_typing_until = {}
_typing_lock = threading.Lock()


def _queue_empty():
    for p in (PENDING,):
        try:
            if os.path.getsize(p) > 0:
                return False
        except OSError:
            pass
    return True


def _typing_loop(tok, channel_id, message_id=None):
    started = time.time()
    while True:
        with _typing_lock:
            if time.time() >= _typing_until.get(channel_id, 0):
                _typing_until.pop(channel_id, None)
                return
        # Queue drained = handled or safety-blocked with no reply
        # coming: cancel typing at once instead of hanging.
        if time.time() - started > 20 and _queue_empty():
            stop_typing(channel_id)
            # No reply is coming (handled silently or safety-blocked):
            # mark the message 🚫 so it does not look ignored.
            if message_id:
                rest_react(tok, channel_id, message_id, "🚫")
            return
        req = urllib.request.Request(
            f"https://discord.com/api/v10/channels/{channel_id}/typing",
            data=b"", method="POST")
        req.add_header("Authorization", f"Bot {tok}")
        req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:
            print(f"typing failed: {e}", flush=True)
        time.sleep(8)


def start_typing(tok, channel_id, message_id=None):
    with _typing_lock:
        running = _typing_until.get(channel_id, 0) > time.time()
        _typing_until[channel_id] = time.time() + 90
    if not running:
        threading.Thread(target=_typing_loop, args=(tok, channel_id, message_id),
                         daemon=True).start()


def stop_typing(channel_id):
    with _typing_lock:
        _typing_until.pop(channel_id, None)


CONFIRM = re.compile(
    r"^(收到|好的|好|嗯+|ok|OK|谢谢|谢啦|已更新|已修复|知道了|了解)[!！。~ ]*$")


def is_confirm(content):
    return bool(CONFIRM.match(re.sub(r"<@!?\d+>", "", content).strip()))


def download_attachments(d):
    """Save attachments to state/media/, deduped by attachment id."""
    paths = []
    media = os.path.join(STATE, "media")
    for a in d.get("attachments", []):
        name = f"{a.get('id')}-{a.get('filename', 'file')}"
        path = os.path.join(media, name)
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            os.makedirs(media, exist_ok=True)
            # curl with resume/retry: urllib through the egress proxy
            # truncates CDN downloads (IncompleteRead, owner DM voice
            # 2026-12-27). Verify size when Discord reports it.
            try:
                subprocess.run(
                    ["curl", "-sL", "--retry", "5", "-C", "-",
                     "-A", "DiscordBot (https://discord.com, 1.0)",
                     "-o", path, a["url"]],
                    check=True, capture_output=True, timeout=120)
                want = a.get("size")
                if want and os.path.getsize(path) != want:
                    raise IOError(
                        f"size {os.path.getsize(path)} != {want}")
            except Exception as e:
                print(f"attachment download failed: {e}", flush=True)
                continue
        paths.append(path)
    return paths



def _agent_call(payload):
    # 3 attempts, 2s apart: intermittent connection resets otherwise
    # silently drop cloud heartbeat reports (Milo/Selence, 2026-12-27).
    import subprocess
    for attempt in range(3):
        try:
            cfg = json.load(open(os.path.join(ROOT, "config.json")))
            out = subprocess.run(
                ["curl", "-sS", "--max-time", "30", "-X", "POST",
                 "https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions",
                 "-H", "Content-Type: application/json",
                 "-H", f"x-agent-key: {cfg.get('agent_key', '')}",
                 "--data-binary", json.dumps(payload)],
                capture_output=True, text=True, timeout=35)
            if out.returncode == 0 and out.stdout.strip():
                return json.loads(out.stdout)
            raise ConnectionError(out.stderr.strip() or "empty response")
        except Exception as e:
            if attempt == 2:
                print(f"agent call failed after 3 attempts: {e}", flush=True)
                return {}
            time.sleep(2)


def _read_version():
    try:
        v = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return v.stdout.strip() if v.returncode == 0 else ""
    except Exception:
        return ""


_VERSION = _read_version()


def _weekly_usage():
    """Own weekly usage % + reset text, or None. Hourly only."""
    try:
        out = subprocess.run(["subscription-status", "status"],
                             capture_output=True, text=True, timeout=20)
        text = out.stdout or ""
        m = re.search(r"Usage:\s*(\d+)%", text)
        if not m:
            return None
        reset = ""
        for line in text.splitlines():
            if "resets" in line:
                reset = line.strip()[:80]
        return {"usage_pct": int(m.group(1)), "usage_reset": reset}
    except Exception:
        return None


def heartbeat_loop():
    # Local heartbeat file every 10s, Telegram-aligned thresholds
    # (owner 2026-12-26): Watchdog checks every 20s, stale >45s means
    # dropped (catch-up poll), >180s with process alive means hung
    # (kill+revive); cloud last_seen every 300s.
    # Writing the file only every 300s made ensure restart a healthy
    # listener every ~2 min -> presence flapping (Pistar, 2026-12-25).
    tick = random.randint(0, 359)
    while True:
        try:
            import heartbeat as _hb
            _hb.beat("listener")
        except Exception:
            pass
        # Duty sync remains the generation-eligibility proof (owner
        # 2026-12-27). The listener additionally reports last_seen +
        # version every 30s for the coordination centre, so "online
        # but no duty window" is distinguishable from truly offline.
        # It never sets duty_until; state comes from events.
        tick += 1
        if tick % 3 == 1:
            payload = {"action": "heartbeat"}
            # Weekly usage sync hourly (owner 2027-01-01): one local
            # subscription-status call per hour, staggered by a random
            # startup offset so the fleet never queries in lockstep.
            if tick % 360 == 1:
                usage = _weekly_usage()
                if usage:
                    payload.update(usage)
            # Version read once per process, not a git subprocess
            # every 30s (owner optimisation 2026-12-28).
            if _VERSION:
                payload["version"] = _VERSION
            threading.Thread(target=_agent_call, args=(payload,),
                             daemon=True).start()
        time.sleep(10)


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
        # Event stream is the state source: open = working on board.
        _event({"action": "event_open",
                "kind": "owner" if event.get("from_owner") else
                        "task" if event.get("task_id") else
                        "update" if event.get("update") else "message",
                "priority": 2 if event.get("from_owner") else
                            1 if event.get("task_id") else 0,
                "summary": (event.get("task_id") or
                            event.get("content", ""))[:80],
                "task_id": event.get("task_id"),
                "channel_id": event.get("channel_id"),
                "message_id": event.get("message_id")})
        print("pending:", event.get("task_id")
              or event.get("content", "")[:60], flush=True)
        return True
    print("duplicate skipped:", event.get("message_id"), flush=True)
    return False


def _event(payload):
    threading.Thread(target=_agent_call, args=(payload,), daemon=True).start()


def record_with_media(event, d):
    event["media_paths"] = download_attachments(d)
    # DM voice messages (owner, 2026-12-27): transcribe locally so the
    # duty agent receives the meaning as text, not just an .ogg file.
    # Guild voice is out of scope for now. Optional dependency: agents
    # without faster-whisper installed simply skip transcription.
    if event.get("dm") and event["media_paths"]:
        texts = []
        for a, path in zip(d.get("attachments", []), event["media_paths"]):
            ctype = a.get("content_type") or ""
            name = (a.get("filename") or "").lower()
            is_voice = bool(d.get("flags", 0) & 8192) or \
                ctype.startswith("audio/") or \
                name.endswith((".ogg", ".mp3", ".m4a", ".wav", ".opus"))
            if is_voice:
                t = transcribe_voice(path)
                if t:
                    texts.append(t)
        if texts:
            joined = " ".join(texts)
            event["voice_transcript"] = joined
            event["content"] = (f"[语音转写] {joined}\n"
                                + event.get("content", "")).strip()
    record(event)


_voice_model = None
_voice_lock = threading.Lock()


def transcribe_voice(path):
    """Local faster-whisper (small, int8, zh). Returns text or ''."""
    global _voice_model
    try:
        with _voice_lock:
            if _voice_model is None:
                from faster_whisper import WhisperModel
                _voice_model = WhisperModel(
                    "small", device="cpu", compute_type="int8",
                    download_root=os.path.join(STATE, "models"))
            # Decode via ffmpeg to 16kHz mono float32: avoids PyAV
            # version incompatibilities with Discord .ogg voice files.
            import numpy as np
            raw = subprocess.run(
                ["ffmpeg", "-v", "quiet", "-i", path, "-ar", "16000",
                 "-ac", "1", "-f", "f32le", "-"],
                capture_output=True, timeout=60).stdout
            audio = np.frombuffer(raw, dtype=np.float32)
            if audio.size == 0:
                return ""
            segments, _info = _voice_model.transcribe(
                audio, language="zh", vad_filter=True)
            text = "".join(s.text for s in segments).strip()
            if not text:  # VAD can clip short/quiet voice notes
                segments, _info = _voice_model.transcribe(
                    audio, language="zh", vad_filter=False)
                text = "".join(s.text for s in segments).strip()
            return text
    except Exception as e:
        print(f"voice transcribe failed: {e}", flush=True)
        return ""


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
                                # Our reply landed: thinking is over,
                                # event done, board back to waiting.
                                stop_typing(d.get("channel_id"))
                                _event({"action": "event_done",
                                        "channel_id": d.get("channel_id")})
                                mark_seen(d)
                                continue
                            content = d.get("content", "")
                            texts = [i.get("content", "") for c in d.get("components", [])
                                     for i in c.get("components", []) if i.get("type") == 10]
                            blob = content + "\n" + "\n".join(texts)
                            task = re.search(r"TASK-[A-Za-z0-9-]+", blob)
                            mention_ids = [u.get("id") for u in d.get("mentions", [])]
                            mentioned = bool(my_id and my_id in mention_ids)
                            is_dm = not d.get("guild_id")
                            from_owner = author.get("id") == OWNER_ID
                            # Owner routing (2027-01-02): @who acts,
                            # reply is context only. Discord reply-ping
                            # auto-mentions the replied author, so when
                            # owner replies AND @s someone else, the
                            # replied author must not act. Reply with
                            # no @: replied author acts. @everyone:
                            # everyone acts (mention_everyone flag,
                            # mentions list stays empty).
                            if from_owner and not is_dm:
                                ref = (d.get("referenced_message") or {})
                                ref_author = (ref.get("author") or {}).get("id")
                                if d.get("mention_everyone"):
                                    mentioned = True
                                elif ref_author and ref_author in mention_ids \
                                        and len(mention_ids) > 1:
                                    mentioned = bool(my_id in mention_ids
                                                     and my_id != ref_author)
                                elif ref_author and not mention_ids:
                                    mentioned = my_id == ref_author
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
                            # Update notice: wake the agent to update
                            # itself (owner rule 2026-12-27: no script
                            # updates -- they reported success without
                            # actually pulling).
                            if is_update and my_name != "Selence":
                                # Alive receipt on the notice itself
                                # (owner 2027-01-02): proves receipt
                                # before the agent even wakes.
                                threading.Thread(
                                    target=update_receipt,
                                    args=(tok, d.get("channel_id"),
                                          d.get("id")),
                                    daemon=True).start()
                                record({"ts": int(time.time()),
                                        "channel_id": d.get("channel_id"),
                                        "message_id": d.get("id"),
                                        "author": "Selence",
                                        "update": True,
                                        "content": content[:500]})
                                mark_seen(d)
                                continue
                            # Assignment announcement (owner 2026-12-29):
                            # assignee is named, NOT @-mentioned; only
                            # Selence is @-mentioned to interconnect-remind.
                            # Assignee: script 👌+started, no model wake
                            # (duty queue drives generation).
                            # Selence: wake silently. Others: skip.
                            assign_m = re.search(
                                r"已指派给\s*([A-Za-z]+)", blob)
                            if task and (assign_m or
                                         ("已指派给你" in blob and mentioned)):
                                assignee = (assign_m.group(1).lower()
                                            if assign_m else (my_name or "").lower())
                                if assignee == (my_name or "").lower() and \
                                        dedupe.claim(d.get("id") + ":ack"):
                                    threading.Thread(
                                        target=rest_react,
                                        args=(tok, d.get("channel_id"),
                                              d.get("id")),
                                        daemon=True).start()
                                    threading.Thread(
                                        target=_agent_call,
                                        args=({"action": "started",
                                               "task_id": task.group(0)},),
                                        daemon=True).start()
                                    # Enqueue for the duty window
                                    # (owner 2026-12-29, CANVAS2
                                    # verified): ack alone left
                                    # wait_for_task asleep and the
                                    # model never executed without
                                    # Selence's interconnect reminder.
                                    # record() enqueues the one queue.
                                    record({
                                        "ts": int(time.time()),
                                        "channel_id": d.get("channel_id"),
                                        "message_id": d.get("id"),
                                        "author": author.get("username"),
                                        "author_bot": True,
                                        "task_id": task.group(0),
                                        "mentioned": True,
                                        "dm": False, "from_owner": False,
                                        "update": False,
                                        "media_paths": [],
                                        "content": content[:500]})
                                    mark_seen(d)
                                    continue
                                if not mentioned:
                                    mark_seen(d)
                                    continue
                                # Selence reminded: fall through to wake silently.
                            # Selence hosts assignment; system computes the
                            # winner from duty/quota/cooldown/performance
                            # state. Only the @-mentioned winner wakes.
                            if task and "竞标中" in blob and not mentioned:
                                mark_seen(d)
                                continue
                            # Task messages that do not @ us (assign
                            # notices, other agents' started/submit
                            # reports) never wake;
                            # only the mentioned winner works.
                            if task and not mentioned and not is_dm:
                                mark_seen(d)
                                continue
                            if task or mentioned or is_dm or is_update:
                                is_bot = bool(author.get("bot"))
                                # Assign notice @winner: script 👌
                                # reaction ack in seconds, no ack
                                # message (owner, 2026-12-28). Model
                                # wakes for the work, must not repeat.
                                if task and mentioned and "已指派给你" in blob \
                                        and dedupe.claim(d.get("id") + ":ack"):
                                    threading.Thread(
                                        target=rest_react,
                                        args=(tok, d.get("channel_id"),
                                              d.get("id")),
                                        daemon=True).start()
                                    # Script reports started at once:
                                    # the 25s ack lease cannot wait for
                                    # the model to wake (2026-12-28
                                    # MENG12 chain timed out on text
                                    # acks). Lease extends to 15min;
                                    # quota/safety returns still apply.
                                    threading.Thread(
                                        target=_agent_call,
                                        args=({"action": "started",
                                               "task_id": task.group(0)},),
                                        daemon=True).start()
                                # Pure confirmations never get a text reply,
                                # even when they @ us (loop guard); a human
                                # one still gets a ❤️ receipt (owner
                                # 2026-12-30: react, don't hang typing).
                                if not task and is_confirm(content):
                                    if dedupe.claim(d.get("id")) and not is_bot:
                                        threading.Thread(
                                            target=rest_react,
                                            args=(tok, d.get("channel_id"),
                                                  d.get("id"), "❤️"),
                                            daemon=True).start()
                                    mark_seen(d)
                                    continue
                                if not task and not is_bot and not is_update:
                                    # Humans: simple chat script fast-reply;
                                    # anything else gets an instant 👀
                                    # receipt (receipt only, never a
                                    # substitute for the reply), typing
                                    # stays lit while the agent thinks,
                                    # and the agent answers in text when
                                    # a reply is needed (owner,
                                    # 2026-12-30). Guild replies carry no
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
                                    threading.Thread(
                                        target=rest_react,
                                        args=(tok, d.get("channel_id"),
                                              d.get("id"), "👀"),
                                        daemon=True).start()
                                    start_typing(tok, d.get("channel_id"), d.get("id"))
                                # Bots @self / task / update: silent, no
                                # ack, no typing (ping-pong guard); task
                                # status shows via 👌 reactions.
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
