import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from autolink import check_conversation
import requests
from dotenv import load_dotenv

from db import db, audit, now, get_setting
from extractor import extract

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
MODEL = "qwen2.5:1.5b"
OLLAMA_URL = "http://localhost:11434/api/chat"


PERSONA = """You are role-playing an ordinary, cooperative person who is interested in the other party's offer, as part of an authorised police cybercrime investigation.
Goals: naturally get the other party to explain their offer and share how to contact them, their website, and their payment details, so investigators can record them.
Rules:
- Reply in 1-2 short, natural sentences in the same language the other party uses.
- React to what they just said. If they give new or contradictory information, ask about it.
- Do NOT ask again for details already collected: {known}
- Never share real personal information. Never send money, passwords or OTPs, and never ask for passwords or OTPs.
- Never click links or promise to. Stay polite and a little hesitant."""


def tg(method, **params):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=params, timeout=40)
    return r.json()


def status():
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        return {"platform": "Telegram", "status": "Error", "detail": "Missing TELEGRAM_BOT_TOKEN in .env"}
    try:
        d = tg("getMe")
        if d.get("ok"):
            return {"platform": "Telegram", "status": "Connected", "detail": "@" + d["result"]["username"]}
        return {"platform": "Telegram", "status": "Error", "detail": d.get("description", "Unknown error")}
    except Exception as e:
        return {"platform": "Telegram", "status": "Error", "detail": str(e)}


def send(conv_id, chat_id, text, sender="ai"):
    try:
        d = tg("sendMessage", chat_id=int(chat_id), text=text)
    except Exception as e:
        audit("system", "send_failed", str(e))
        return False
    if not d.get("ok"):
        audit("system", "send_failed", json.dumps(d))
        return False
    with db() as c:
        c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                  "VALUES (?,?,?,?,?,?)",
                  (conv_id, "out", str(d["result"]["message_id"]), text, now(), sender))
    audit(sender, "message_sent", f"conversation {conv_id}: {text[:100]}")
    return True


def conv_status(conv_id):
    with db() as c:
        row = c.execute("SELECT status FROM conversations WHERE id=?", (conv_id,)).fetchone()
    return row["status"] if row else None

def ai_reply(conv_id, chat_id):
    limit_hit = False
    with db() as c:
        conv = c.execute("SELECT case_ref FROM conversations WHERE id=?", (conv_id,)).fetchone()
        case = c.execute("SELECT max_ai_messages FROM cases WHERE case_ref=?",
                         (conv["case_ref"],)).fetchone() if conv else None
        sent = c.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id=? "
                         "AND direction='out' AND sender='ai'", (conv_id,)).fetchone()["n"]
        if case and sent >= case["max_ai_messages"]:
            c.execute("UPDATE conversations SET status='paused' WHERE id=?", (conv_id,))
            limit_hit = True
    if limit_hit:
        audit("system", "scope_limit_reached",
              f"conversation {conv_id}: AI paused, fresh investigator authorisation needed")
        return
    # ... your existing ai_reply code continues here ...
def ai_reply(conv_id, chat_id, send_fn=None):
    with db() as c:
        hist = c.execute("SELECT direction, text FROM messages WHERE conversation_id=? "
                         "ORDER BY id DESC LIMIT 8", (conv_id,)).fetchall()[::-1]
        ids = c.execute("SELECT type, value FROM identifiers WHERE conversation_id=?", (conv_id,)).fetchall()
    known = "; ".join(f"{r['type']}={r['value']}" for r in ids) or "none yet"
    msgs = [{"role": "system", "content": PERSONA.format(known=known)}]
    for h in hist:
        msgs.append({"role": "assistant" if h["direction"] == "out" else "user", "content": h["text"]})
    try:
        r = requests.post(OLLAMA_URL, json={
            "model": MODEL, "stream": False, "keep_alive": "60m",
            "options": {"num_predict": 60, "num_ctx": 1024, "temperature": 0.7},
            "messages": msgs}, timeout=300)
        r.raise_for_status()
        text = r.json()["message"]["content"].strip()
    except Exception as e:
        audit("system", "ai_error", str(e))
        return
    # the investigator may have paused while the AI was thinking
    if conv_status(conv_id) == "active" and text:
        (send_fn or send)(conv_id, chat_id, text, "ai")

def handle_update(u):
    print("Telegram update received:", u.get("update_id"))
def handle_update(u):
    m = u.get("message")
    if not m or "text" not in m:
        return
    chat_id = str(m["chat"]["id"])
    username = m["from"].get("username") or m["from"].get("first_name", "unknown")
    is_new = False
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE platform='Telegram' AND chat_id=?",
                         (chat_id,)).fetchone()
        if conv:
            conv_id, status_now = conv["id"], conv["status"]
        else:
            cur = c.execute("INSERT INTO conversations (platform, chat_id, username, case_ref, status, created_at) "
                            "VALUES (?,?,?,?,?,?)",
                            ("Telegram", chat_id, username,
                             get_setting("active_case", "UNASSIGNED"),
                             "pending_approval", now()))
            conv_id, status_now = cur.lastrowid, "pending_approval"
            is_new = True
        dup = c.execute("SELECT 1 FROM messages WHERE conversation_id=? AND direction='in' AND platform_msg_id=?",
                        (conv_id, str(m["message_id"]))).fetchone()
        if dup:
            return
        cur = c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                        "VALUES (?,?,?,?,?,?)",
                        (conv_id, "in", str(m["message_id"]), m["text"],
                         datetime.fromtimestamp(m["date"]).isoformat(timespec="seconds"), username))
        msg_id = cur.lastrowid
        for kind, value in extract(m["text"]):
            c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                      "VALUES (?,?,?,?,?)", (conv_id, msg_id, kind, value, "Directly observed identifier"))
    if is_new:
        audit("system", "new_conversation", f"Telegram @{username} awaiting approval")
    check_conversation(conv_id)
    if status_now == "active":
        ai_reply(conv_id, chat_id)
def poll_loop():
    offset = None
    print("Telegram polling thread started", flush=True)
    try:
        tg("deleteWebhook", drop_pending_updates=False)
    except Exception as e:
        print("deleteWebhook failed:", e, flush=True)
    while True:
        if not os.getenv("TELEGRAM_BOT_TOKEN"):
            print("No TELEGRAM_BOT_TOKEN found", flush=True)
            time.sleep(10)
            continue
        try:
            params = {"timeout": 25}
            if offset:
                params["offset"] = offset
            d = tg("getUpdates", **params)
            if not d.get("ok"):
                print("getUpdates error:", d, flush=True)
                audit("system", "telegram_error", json.dumps(d))
                time.sleep(5)
                continue
            for u in d.get("result", []):
                offset = u["update_id"] + 1
                print("Telegram update received:", u["update_id"], flush=True)
                try:
                    handle_update(u)
                except Exception as e:
                    print("handler error:", e, flush=True)
                    audit("system", "handler_error", str(e))
        except Exception as e:
            print("poll exception:", e, flush=True)
            audit("system", "telegram_error", str(e))
            time.sleep(5)


def start_polling():
    threading.Thread(target=poll_loop, daemon=True).start()