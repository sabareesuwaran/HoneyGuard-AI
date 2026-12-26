import json
import os
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

from autolink import check_conversation
from db import db, audit, now, get_setting
from extractor import extract
from telegram_connector import ai_reply

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
GRAPH = "https://graph.facebook.com/v21.0"


def _cfg():
    return os.getenv("INSTAGRAM_TOKEN", ""), os.getenv("INSTAGRAM_ACCOUNT_ID", "")


def status():
    token, acc = _cfg()
    if not token or not acc:
        return {"platform": "Instagram", "status": "Error",
                "detail": "Missing INSTAGRAM_TOKEN or INSTAGRAM_ACCOUNT_ID (waiting for Meta access)"}
    try:
        r = requests.get(f"{GRAPH}/{acc}", params={"fields": "username"},
                         headers={"Authorization": f"Bearer {token}"}, timeout=10)
        d = r.json()
        if r.ok:
            return {"platform": "Instagram", "status": "Connected", "detail": f"@{d.get('username')}"}
        return {"platform": "Instagram", "status": "Error",
                "detail": d.get("error", {}).get("message", "Unknown error")}
    except Exception as e:
        return {"platform": "Instagram", "status": "Error", "detail": str(e)}


def send(conv_id, chat_id, text, sender="ai"):
    token, acc = _cfg()
    if not token or not acc:
        audit("system", "send_failed", "Instagram: no credentials configured")
        return False
    try:
        r = requests.post(f"{GRAPH}/{acc}/messages",
                          headers={"Authorization": f"Bearer {token}"},
                          json={"recipient": {"id": chat_id}, "message": {"text": text}}, timeout=30)
        d = r.json()
    except Exception as e:
        audit("system", "send_failed", str(e))
        return False
    if not r.ok:
        audit("system", "send_failed", json.dumps(d)[:300])
        return False
    with db() as c:
        c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                  "VALUES (?,?,?,?,?,?)", (conv_id, "out", d.get("message_id", ""), text, now(), sender))
    audit(sender, "message_sent", f"Instagram conversation {conv_id}: {text[:100]}")
    return True


def handle_message(ev):
    msg = ev.get("message", {})
    if msg.get("is_echo") or "text" not in msg:
        return
    chat_id = ev["sender"]["id"]
    is_new = False
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE platform='Instagram' AND chat_id=?",
                         (chat_id,)).fetchone()
        if conv:
            conv_id, status_now = conv["id"], conv["status"]
        else:
            cur = c.execute("INSERT INTO conversations (platform, chat_id, username, case_ref, status, created_at) "
                            "VALUES (?,?,?,?,?,?)",
                            ("Instagram", chat_id, chat_id, get_setting("active_case", "UNASSIGNED"),
                             "pending_approval", now()))
            conv_id, status_now, is_new = cur.lastrowid, "pending_approval", True
        dup = c.execute("SELECT 1 FROM messages WHERE conversation_id=? AND direction='in' AND platform_msg_id=?",
                        (conv_id, msg["mid"])).fetchone()
        if dup:
            return
        cur = c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                        "VALUES (?,?,?,?,?,?)",
                        (conv_id, "in", msg["mid"], msg["text"],
                         datetime.fromtimestamp(int(ev["timestamp"]) / 1000).isoformat(timespec="seconds"),
                         chat_id))
        msg_id = cur.lastrowid
        for kind, value in extract(msg["text"]):
            c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                      "VALUES (?,?,?,?,?)", (conv_id, msg_id, kind, value, "Directly observed identifier"))
    if is_new:
        audit("system", "new_conversation", f"Instagram {chat_id} awaiting approval")
    check_conversation(conv_id)
    if status_now == "active":
        ai_reply(conv_id, chat_id, send_fn=send)


def handle_payload(payload):
    try:
        for entry in payload.get("entry", []):
            for ev in entry.get("messaging", []):
                handle_message(ev)
    except Exception as e:
        audit("system", "handler_error", f"Instagram: {e}")