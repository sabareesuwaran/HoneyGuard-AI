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
    return os.getenv("WHATSAPP_TOKEN", ""), os.getenv("WHATSAPP_PHONE_ID", "")


def status():
    token, pid = _cfg()
    if not token or not pid:
        return {"platform": "WhatsApp", "status": "Error",
                "detail": "Missing WHATSAPP_TOKEN or WHATSAPP_PHONE_ID (waiting for API access)"}
    try:
        r = requests.get(f"{GRAPH}/{pid}", params={"fields": "display_phone_number"},
                         headers={"Authorization": f"Bearer {token}"}, timeout=10)
        d = r.json()
        if r.ok:
            return {"platform": "WhatsApp", "status": "Connected",
                    "detail": f"test number {d.get('display_phone_number')}"}
        return {"platform": "WhatsApp", "status": "Error",
                "detail": d.get("error", {}).get("message", "Unknown error")}
    except Exception as e:
        return {"platform": "WhatsApp", "status": "Error", "detail": str(e)}


def send(conv_id, chat_id, text, sender="ai"):
    token, pid = _cfg()
    if not token or not pid:
        audit("system", "send_failed", "WhatsApp: no credentials configured")
        return False
    try:
        r = requests.post(f"{GRAPH}/{pid}/messages",
                          headers={"Authorization": f"Bearer {token}"},
                          json={"messaging_product": "whatsapp", "to": chat_id,
                                "type": "text", "text": {"body": text}}, timeout=30)
        d = r.json()
    except Exception as e:
        audit("system", "send_failed", str(e))
        return False
    if not r.ok:
        audit("system", "send_failed", json.dumps(d)[:300])
        return False
    wamid = d["messages"][0]["id"]
    with db() as c:
        c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                  "VALUES (?,?,?,?,?,?)", (conv_id, "out", wamid, text, now(), sender))
    audit(sender, "message_sent", f"WhatsApp conversation {conv_id}: {text[:100]}")
    return True


def handle_message(m, names):
    chat_id = m["from"]
    username = names.get(chat_id) or chat_id
    is_new = False
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE platform='WhatsApp' AND chat_id=?",
                         (chat_id,)).fetchone()
        if conv:
            conv_id, status_now = conv["id"], conv["status"]
        else:
            cur = c.execute("INSERT INTO conversations (platform, chat_id, username, case_ref, status, created_at) "
                            "VALUES (?,?,?,?,?,?)",
                            ("WhatsApp", chat_id, username, get_setting("active_case", "UNASSIGNED"),
                             "pending_approval", now()))
            conv_id, status_now, is_new = cur.lastrowid, "pending_approval", True
        dup = c.execute("SELECT 1 FROM messages WHERE conversation_id=? AND direction='in' AND platform_msg_id=?",
                        (conv_id, m["id"])).fetchone()
        if dup:
            return
        text = m["text"]["body"]
        cur = c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                        "VALUES (?,?,?,?,?,?)",
                        (conv_id, "in", m["id"], text,
                         datetime.fromtimestamp(int(m["timestamp"])).isoformat(timespec="seconds"), username))
        msg_id = cur.lastrowid
        for kind, value in extract(text):
            c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                      "VALUES (?,?,?,?,?)", (conv_id, msg_id, kind, value, "Directly observed identifier"))
    if is_new:
        audit("system", "new_conversation", f"WhatsApp {username} awaiting approval")
    check_conversation(conv_id)
    if status_now == "active":
        ai_reply(conv_id, chat_id, send_fn=send)


def handle_payload(payload):
    try:
        for entry in payload.get("entry", []):
            for ch in entry.get("changes", []):
                v = ch.get("value", {})
                names = {c["wa_id"]: c.get("profile", {}).get("name", "") for c in v.get("contacts", [])}
                for m in v.get("messages", []):
                    if m.get("type") == "text":
                        handle_message(m, names)
                    else:
                        audit("system", "unsupported_message_type", m.get("type", "unknown"))
    except Exception as e:
        audit("system", "handler_error", f"WhatsApp: {e}")