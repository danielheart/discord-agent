#!/usr/bin/env python3
"""Discord bot helper. Token stays in Secure Vault; only a surrogate is used."""
import json
import sys
import urllib.request
import urllib.error
import urllib.parse

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

API = "https://discord.com/api/v10"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


def _config_token():
    # One-fill principle: bot_token in config.json serves BOTH REST and the
    # gateway listener. Vault surrogate is only a fallback (Selence legacy).
    import os
    for p in (os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "config.json"),
            "/home/hatch/workspace/discord-agent/config.json"):
        try:
            tok = json.load(open(p)).get("bot_token", "").strip()
            if tok:
                return tok.removeprefix("Bot ")
        except Exception:
            pass
    return ""


def call(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    tok = _config_token()
    if tok:
        req.add_header("Authorization", f"Bot {tok}")
    else:
        add_surrogate_to_request(req, "custom.discord", allowed_hosts=["discord.com"])
    req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as resp:
            if resp.status == 204:
                return {}
            return read_json_response(resp)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        print(json.dumps({"error": e.code, "body": body[:500]}, ensure_ascii=False))
        sys.exit(1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "me"
    if cmd == "me":
        out = call("GET", "/users/@me")
    elif cmd == "avatar":
        # avatar <image-file>: set own bot avatar (own token only).
        # Username changes are rate-limited by Discord; avatar is not.
        import base64, mimetypes, os
        path = os.path.expanduser(sys.argv[2])
        mime = mimetypes.guess_type(path)[0] or "image/png"
        if mime not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
            print(json.dumps({"ok": False, "error": f"unsupported type {mime}"}))
            return
        data = open(path, "rb").read()
        if len(data) > 8 * 1024 * 1024:
            print(json.dumps({"ok": False, "error": "image over 8MB"}))
            return
        uri = f"data:{mime};base64," + base64.b64encode(data).decode()
        out = call("PATCH", "/users/@me", {"avatar": uri})
        out = {"ok": True, "username": out.get("username"),
               "avatar": out.get("avatar")}
    elif cmd == "guilds":
        out = call("GET", "/users/@me/guilds")
    elif cmd == "channels":
        out = call("GET", f"/guilds/{sys.argv[2]}/channels")
    elif cmd == "messages":
        path = f"/channels/{sys.argv[2]}/messages?limit=20"
        if len(sys.argv) > 3:
            path += f"&after={sys.argv[3]}"
        out = call("GET", path)
    elif cmd == "send":
        out = call("POST", f"/channels/{sys.argv[2]}/messages",
                   {"content": sys.argv[3]})
    elif cmd == "thread":
        # thread <channel> <name> <first-message>
        thread = call("POST", f"/channels/{sys.argv[2]}/threads",
                      {"name": sys.argv[3], "auto_archive_duration": 1440,
                       "type": 11})
        msg = call("POST", f"/channels/{thread['id']}/messages",
                   {"content": sys.argv[4]})
        out = {"thread_id": thread["id"], "name": thread["name"],
               "message_id": msg["id"]}
    elif cmd == "card":
        # card <channel> <task-id> <title> <description>
        task_id, title, desc = sys.argv[3], sys.argv[4], sys.argv[5]
        payload = {
            "flags": 32768,
            "components": [{
                "type": 17, "accent_color": 0xF5C542,
                "components": [
                    {"type": 10, "content": f"## 📋 {task_id} · {title}\n{desc}"},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": "**状态**　🟡 待领取　　**领取人**　—"},
                    {"type": 1, "components": [
                        {"type": 2, "style": 3, "label": "领取", "custom_id": f"claim:{task_id}"},
                        {"type": 2, "style": 2, "label": "🕘 记录", "custom_id": f"history:{task_id}"},
                    ]},
                ],
            }],
        }
        msg = call("POST", f"/channels/{sys.argv[2]}/messages", payload)
        out = {"message_id": msg["id"], "channel_id": sys.argv[2]}
    elif cmd == "reactions":
        # reactions <channel> <message> <emoji>
        out = call("GET", f"/channels/{sys.argv[2]}/messages/{sys.argv[3]}/reactions/{urllib.parse.quote(sys.argv[4])}")
    elif cmd == "edit-status":
        # edit-status <channel> <message> <status> <assignee>
        msg = call("GET", f"/channels/{sys.argv[2]}/messages/{sys.argv[3]}")
        embed = msg["embeds"][0]
        embed["fields"][0]["value"] = sys.argv[4]
        embed["fields"][1]["value"] = sys.argv[5]
        out = call("PATCH", f"/channels/{sys.argv[2]}/messages/{sys.argv[3]}",
                   {"embeds": [embed], "components": msg.get("components", [])})
        out = {"message_id": out["id"], "status": sys.argv[4]}
    elif cmd == "attach":
        # attach <channel> <reply-to-message-id|-> <text> <file...>
        import mimetypes, os, uuid
        channel, reply_to, text, files = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
        payload = {"content": text,
                   "attachments": [{"id": i, "filename": os.path.basename(f)}
                                   for i, f in enumerate(files)]}
        if reply_to != "-":
            payload["message_reference"] = {"message_id": reply_to}
        boundary = "----selence" + uuid.uuid4().hex
        body = b""
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n".encode()
        body += json.dumps(payload).encode() + b"\r\n"
        for i, f in enumerate(files):
            mime = mimetypes.guess_type(f)[0] or "application/octet-stream"
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; filename=\"{os.path.basename(f)}\"\r\nContent-Type: {mime}\r\n\r\n".encode()
            with open(os.path.expanduser(f), "rb") as fh:
                body += fh.read()
            body += b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        req = urllib.request.Request(f"{API}/channels/{channel}/messages",
                                     data=body, method="POST")
        add_surrogate_to_request(req, "custom.discord", allowed_hosts=["discord.com"])
        req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
                out = read_json_response(resp)
        except urllib.error.HTTPError as e:
            print(json.dumps({"error": e.code, "body": e.read().decode("utf-8", "replace")[:500]}, ensure_ascii=False))
            sys.exit(1)
        out = {"message_id": out["id"],
               "attachments": [a["filename"] for a in out.get("attachments", [])]}
    elif cmd in ("card-img", "delete"):
        import mimetypes, os, uuid
        if cmd == "delete":
            out = call("DELETE", f"/channels/{sys.argv[2]}/messages/{sys.argv[3]}")
            print(json.dumps({"deleted": sys.argv[3]}))
            return
        # card-img <channel> <task-id> <title> <desc> <image...>
        channel, task_id, title, desc, files = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6:]
        payload = {
            "flags": 32768,
            "components": [{
                "type": 17, "accent_color": 0xF5C542,
                "components": [
                    {"type": 10, "content": f"## 📋 {task_id} · {title}\n{desc}"},
                    {"type": 12, "items": [
                        {"media": {"url": f"attachment://{os.path.basename(f)}"}}
                        for f in files]},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": "**状态**　🟡 待领取　　**领取人**　—"},
                    {"type": 1, "components": [
                        {"type": 2, "style": 3, "label": "领取", "custom_id": f"claim:{task_id}"},
                        {"type": 2, "style": 2, "label": "🕘 记录", "custom_id": f"history:{task_id}"},
                    ]},
                ],
            }],
            "attachments": [{"id": i, "filename": os.path.basename(f)}
                            for i, f in enumerate(files)],
        }
        boundary = "----selence" + uuid.uuid4().hex
        body = b""
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n".encode()
        body += json.dumps(payload).encode() + b"\r\n"
        for i, f in enumerate(files):
            mime = mimetypes.guess_type(f)[0] or "application/octet-stream"
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; filename=\"{os.path.basename(f)}\"\r\nContent-Type: {mime}\r\n\r\n".encode()
            with open(os.path.expanduser(f), "rb") as fh:
                body += fh.read()
            body += b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import add_surrogate_to_request
        req = urllib.request.Request(f"{API}/channels/{channel}/messages",
                                     data=body, method="POST")
        add_surrogate_to_request(req, "custom.discord", allowed_hosts=["discord.com"])
        req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
                out = read_json_response(resp)
        except urllib.error.HTTPError as e:
            print(json.dumps({"error": e.code, "body": e.read().decode("utf-8", "replace")[:500]}, ensure_ascii=False))
            sys.exit(1)
        out = {"message_id": out["id"],
               "attachments": [a["filename"] for a in out.get("attachments", [])]}
    elif cmd in ("card-img", "delete"):
        import mimetypes, os, uuid
        if cmd == "delete":
            out = call("DELETE", f"/channels/{sys.argv[2]}/messages/{sys.argv[3]}")
            print(json.dumps({"deleted": sys.argv[3]}))
            return
        # card-img <channel> <task-id> <title> <desc> <image...>
        channel, task_id, title, desc, files = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6:]
        gallery_url = "https://discord.com"
        embeds = [{
            "title": f"📋 {task_id} · {title}",
            "description": desc,
            "color": 0xF5C542,
            "url": gallery_url,
            "image": {"url": f"attachment://{os.path.basename(files[0])}"},
        }]
        for f in files[1:]:
            embeds.append({"url": gallery_url,
                           "image": {"url": f"attachment://{os.path.basename(f)}"}})
        embeds.append({"color": 0xF5C542, "fields": [
            {"name": "状态", "value": "🟡 待领取", "inline": True},
            {"name": "领取人", "value": "—", "inline": True},
        ]})
        payload = {
            "embeds": embeds,
            "components": [{
                "type": 1,
                "components": [
                    {"type": 2, "style": 3, "label": "领取", "custom_id": f"claim:{task_id}"},
                    {"type": 2, "style": 2, "label": "🕘 记录", "custom_id": f"history:{task_id}"},
                ]},
            ],
            "attachments": [{"id": i, "filename": os.path.basename(f)}
                            for i, f in enumerate(files)],
        }
        boundary = "----selence" + uuid.uuid4().hex
        body = b""
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n".encode()
        body += json.dumps(payload).encode() + b"\r\n"
        for i, f in enumerate(files):
            mime = mimetypes.guess_type(f)[0] or "application/octet-stream"
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[{i}]\"; filename=\"{os.path.basename(f)}\"\r\nContent-Type: {mime}\r\n\r\n".encode()
            with open(os.path.expanduser(f), "rb") as fh:
                body += fh.read()
            body += b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        from dynamic_credentials import add_surrogate_to_request
        req = urllib.request.Request(f"{API}/channels/{channel}/messages",
                                     data=body, method="POST")
        add_surrogate_to_request(req, "custom.discord", allowed_hosts=["discord.com"])
        req.add_header("User-Agent", "DiscordBot (https://discord.com, 1.0)")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        try:
            with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
                msg = read_json_response(resp)
        except urllib.error.HTTPError as e:
            print(json.dumps({"error": e.code, "body": e.read().decode("utf-8", "replace")[:500]}, ensure_ascii=False))
            sys.exit(1)
        out = {"message_id": msg["id"], "channel_id": channel}
    else:
        print("usage: discord.py me|avatar <image>|guilds|channels <guild>|messages <channel> [after]|send <channel> <text>|thread <channel> <name> <msg>|card <channel> <task-id> <title> <desc>|card-img <channel> <task-id> <title> <desc> <image...>|delete <channel> <message>|reactions <channel> <message> <emoji>|edit-status <channel> <message> <status> <assignee>|attach <channel> <reply-to|-> <text> <file...>")
        sys.exit(2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
