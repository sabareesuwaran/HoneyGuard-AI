"""Aegis fast path: rule-based voice/chat intents. No AI model call, so these answer in milliseconds."""
import os
import re
import time
from datetime import datetime

import requests

from db import db, audit, now

OLLAMA_URL = "http://localhost:11434/api/chat"
FAST_MODEL = os.getenv("AEGIS_FAST_MODEL", "qwen2.5:1.5b")
MAIN_MODEL = os.getenv("AEGIS_MAIN_MODEL", "qwen2.5:3b")
KEEP = object()

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
       "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12}
STATUS_NAME = {"active": "active", "paused": "paused", "pending_approval": "waiting for approval",
               "completed": "completed", "failed": "failed"}
STATE = {"cid": None, "pending": None, "draft": None}

FOCUS_A = re.compile(r"\b(?:view|open|show|select|go to|see|display|focus)\b(?:\s+\w+){0,3}?\s+(?:conversation|chat)\s*#?\s*(\d{1,4})\b")
FOCUS_B = re.compile(r"\b(?:view|open|show|select|go to|see|display|focus)\b(?:\s+(?:the|me|on|to))*\s+#?(\d{1,4})\s+(?:conversation|chat)")
NAV = re.compile(r"^(?:please\s+)?(?:go to|open|show|view|back to|take me to|display)\s+(?:the\s+|my\s+)?(?:all\s+)?(?:conversations?|chats?)(?:\s+page)?$")
LLM_HINT = re.compile(r"https?://|www\.|@\w|\b(analy[sz]e|engage|investigate|scan|verify)\b|"
                      r"\b(create|open|new)\s+(?:a\s+)?case\b|\bcheck (?:this|the)\b", re.I)


def _prep(s):
    s = s.lower()
    s = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", s)
    s = re.sub(r"\b(" + "|".join(ORD) + r")\b", lambda m: str(ORD[m.group(1)]), s)
    s = re.sub(r"\b(" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m.group(1)]), s)
    return re.sub(r"\s+", " ", s)


def _out(reply, page="Conversations", action=None, focus=KEEP):
    d = {"reply": reply, "page": page, "action": action}
    if focus is not KEEP:
        d["focus"] = focus
    return d


def _conv(cid):
    if cid is None:
        return None
    with db() as c:
        r = c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    return dict(r) if r else None


def _current():
    if STATE["cid"] and _conv(STATE["cid"]):
        return STATE["cid"]
    with db() as c:
        r = (c.execute("SELECT id FROM conversations WHERE status IN ('active','paused','pending_approval') "
                       "ORDER BY id DESC LIMIT 1").fetchone()
             or c.execute("SELECT id FROM conversations ORDER BY id DESC LIMIT 1").fetchone())
    return r["id"] if r else None


def _target(low):
    m = (re.search(r"\b(?:conversation|chat|number)\s*#?\s*(\d{1,4})\b", low)
         or re.search(r"\b(?:pause|stop|resume|approve|end|read)\s+(?:the\s+)?#?\s*(\d{1,4})\b", low))
    return int(m.group(1)) if m else _current()


def _who(conv):
    return f"{conv['username']} on {conv['platform']}"


def _counts():
    with db() as c:
        rows = c.execute("SELECT status, COUNT(*) AS n FROM conversations GROUP BY status").fetchall()
    d = {r["status"]: r["n"] for r in rows}
    return sum(d.values()), d


def _summary(d):
    return ", ".join(f"{n} {STATUS_NAME.get(s, s)}" for s, n in d.items())


def _deliver(cid, msg, senders):
    conv = _conv(cid)
    if not conv:
        return _out(f"I could not find conversation {cid}.")
    fn = senders.get(conv["platform"])
    if not fn:
        return _out("Manual replies are not supported for this kind of conversation yet.", focus=cid)
    with db() as c:
        c.execute("UPDATE conversations SET status='paused' WHERE id=? AND status<>'completed'", (cid,))
    audit("investigator", "manual_takeover", f"conversation {cid} via voice")
    ok = fn(conv["id"], conv["chat_id"], msg, "investigator")
    STATE["cid"], STATE["draft"] = cid, None
    if ok:
        return _out(f"Sent to {_who(conv)}. The AI stays paused until you resume it.", focus=cid)
    return _out("The message could not be delivered. Check the audit log.", focus=cid)


def handle_voice(text, senders):
    raw = re.sub(r"\s+", " ", (text or "").strip())
    low = _prep(raw).strip(" .!?,")
    if not low:
        return None

    # explicit send to a numbered conversation (sent by the dictation box)
    m = re.match(r"^send (?:a |the |this )?message to (?:conversation|chat) #?(\d{1,4})\s*[:,-]\s*(.+)$", raw, re.I | re.S)
    if m:
        return _deliver(int(m.group(1)), m.group(2).strip(), senders)

    # typed or spoken draft: take over, read it back, wait for "send it"
    m = re.match(r"^(?:please\s+)?(?:type|write|tell (?:him|her|them)(?: that)?|reply(?: with| to (?:him|her|them))?)"
                 r"\s*[:,]?\s+(.+)$", raw, re.I | re.S)
    if m and len(m.group(1).strip()) > 1 and not re.fullmatch(r"manual(?:ly)?", m.group(1).strip(), re.I):
        msg = m.group(1).strip()
        cid = _current()
        conv = _conv(cid)
        if not conv:
            return _out("There is no conversation to reply in.")
        if conv["platform"] not in senders:
            return _out("Manual replies are not supported for this kind of conversation yet.")
        with db() as c:
            c.execute("UPDATE conversations SET status='paused' WHERE id=? AND status<>'completed'", (cid,))
        STATE.update(cid=cid, draft={"cid": cid, "text": msg}, pending=None)
        audit("investigator", "manual_takeover", f"conversation {cid} via voice draft")
        return _out(f"I have paused the AI in conversation {cid}. Your draft for {_who(conv)} is: {msg}. "
                    "Say send it to send, or cancel to discard.", focus=cid)

    if re.fullmatch(r"(?:yes )?(?:send|send it|send that|send it now|send message|send the message)", low):
        d = STATE["draft"]
        if not d:
            return _out("There is no draft to send. Say manual to dictate a reply.")
        return _deliver(d["cid"], d["text"], senders)

    if re.fullmatch(r"(?:cancel|discard|never ?mind|forget it|clear (?:the )?draft)", low):
        had = STATE["draft"] or STATE["pending"]
        STATE["draft"] = STATE["pending"] = None
        return _out("Cancelled." if had else "There is nothing to cancel.")

    if re.fullmatch(r"(?:yes )?(?:confirm|confirmed|go ahead|do it)", low):
        p = STATE["pending"]
        if not p or time.time() - p["t"] > 90:
            STATE["pending"] = None
            return _out("Nothing is waiting for confirmation.")
        conv = _conv(p["cid"])
        with db() as c:
            c.execute("UPDATE conversations SET status='active' WHERE id=?", (p["cid"],))
            c.execute("UPDATE actions SET status='approved' WHERE id=?", (p["action_id"],))
        STATE["pending"] = None
        audit("investigator", "approved", f"conversation {p['cid']} ({p['op']}) confirmed by voice")
        return _out(f"Confirmed. The AI is now active in conversation {p['cid']} with {_who(conv)}.", focus=p["cid"])

    m = re.match(r"^(?:please\s+)?(approve|resume)\b", low)
    if m:
        op, cid = m.group(1), _target(low)
        conv = _conv(cid)
        if not conv:
            return _out("I could not find that conversation.")
        if conv["status"] == "completed":
            return _out(f"Conversation {cid} is already completed.", focus=cid)
        if conv["status"] == "active":
            return _out(f"Conversation {cid} is already active.", focus=cid)
        STATE["cid"] = cid
        obj = f"Allow the AI to engage in conversation {cid}"
        with db() as c:
            cur = c.execute("INSERT INTO actions (command, action, target, objective, status, created_at) "
                            "VALUES (?,?,?,?,?,?)", (raw, f"{op}_conversation", str(cid), obj, "pending", now()))
            aid = cur.lastrowid
        STATE["pending"] = {"cid": cid, "op": op, "action_id": aid, "t": time.time()}
        act = {"id": aid, "action": f"{op}_conversation", "target": str(cid), "objective": obj}
        return _out(f"Conversation {cid}, {_who(conv)}, case {conv['case_ref']}. "
                    "Say confirm to let the AI engage, or cancel.", action=act, focus=cid)

    if re.match(r"^(?:please\s+)?pause\b", low):
        cid = _target(low)
        conv = _conv(cid)
        if not conv:
            return _out("I could not find that conversation.")
        if conv["status"] == "completed":
            return _out(f"Conversation {cid} is already completed.", focus=cid)
        with db() as c:
            c.execute("UPDATE conversations SET status='paused' WHERE id=?", (cid,))
        STATE["cid"] = cid
        audit("investigator", "pause", f"conversation {cid} via voice")
        return _out(f"Paused conversation {cid} with {_who(conv)}. The AI will not reply until you resume it.", focus=cid)

    if re.match(r"^(?:please\s+)?(?:stop|end|terminate)\b(?:\s+(?:the|this))?\s*(?:ai\s+)?(?:conversation|chat|engagement)", low):
        cid = _target(low)
        conv = _conv(cid)
        if not conv:
            return _out("I could not find that conversation.")
        with db() as c:
            c.execute("UPDATE conversations SET status='completed' WHERE id=?", (cid,))
        STATE["cid"], STATE["draft"] = cid, None
        audit("investigator", "stop", f"conversation {cid} via voice")
        return _out(f"Conversation {cid} ended. No further AI messages will be sent.", focus=cid)

    m = FOCUS_A.search(low) or FOCUS_B.search(low)
    if m:
        cid = int(m.group(1))
        conv = _conv(cid)
        if not conv:
            return _out(f"I could not find conversation {cid}.")
        STATE["cid"] = cid
        with db() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id=?", (cid,)).fetchone()["n"]
        return _out(f"Conversation {cid}: {_who(conv)}, {STATUS_NAME.get(conv['status'], conv['status'])}, "
                    f"case {conv['case_ref']}, {n} messages.", focus=cid)

    if re.match(r"^(?:show|view|open|go to|back to|display)\s+(?:all|every)\s+(?:the\s+)?(?:conversations?|chats?)", low) or NAV.match(low):
        total, d = _counts()
        if not total:
            return _out("There are no conversations yet.", focus=None)
        return _out(f"{total} conversation{'s' if total != 1 else ''}: {_summary(d)}.", focus=None)

    if re.search(r"\b(read (?:the )?(?:last|latest) message|what did (?:he|she|they) say|what was the last message)\b", low):
        cid = _current()
        conv = _conv(cid)
        if not conv:
            return _out("There is no conversation yet.")
        with db() as c:
            r = c.execute("SELECT text FROM messages WHERE conversation_id=? AND direction='in' "
                          "ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        if not r:
            return _out(f"There are no incoming messages in conversation {cid}.")
        return _out(f"Last message from {conv['username']}: {r['text'][:200]}")

    if re.search(r"\b(status report|conversation status|give me (?:a )?summary|summari[sz]e)\b", low):
        cid = _current()
        conv = _conv(cid)
        if not conv:
            return _out("There is no conversation yet.")
        with db() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id=?", (cid,)).fetchone()["n"]
            ids = [r["type"].replace("_", " ") for r in c.execute(
                "SELECT DISTINCT type FROM identifiers WHERE conversation_id=? LIMIT 6", (cid,))]
        found = ("Identifiers found: " + ", ".join(ids) + ".") if ids else "No identifiers found yet."
        return _out(f"Conversation {cid} with {_who(conv)} is {STATUS_NAME.get(conv['status'], conv['status'])}. "
                    f"{n} messages. {found}")

    if re.search(r"\bhow many\b.*\b(?:conversations?|chats?)\b", low):
        total, d = _counts()
        return _out("There are no conversations yet." if not total else f"{total} conversation{'s' if total != 1 else ''}: {_summary(d)}.",
                    page=None)

    if re.search(r"\b(?:list|which|what)\b.*\b(?:conversations?|chats?)\b", low):
        with db() as c:
            rows = c.execute("SELECT id, username, platform, status FROM conversations ORDER BY id DESC LIMIT 4").fetchall()
        if not rows:
            return _out("There are no conversations yet.", page=None)
        return _out("Newest first: " + "; ".join(f"{r['id']}, {r['username']} on {r['platform']}, "
                                                 f"{STATUS_NAME.get(r['status'], r['status'])}" for r in rows) + ".", page=None)

    if re.search(r"\bhow many\b.*\bcases?\b", low):
        with db() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM cases").fetchone()["n"]
        return _out(f"There {'is' if n == 1 else 'are'} {n} case{'s' if n != 1 else ''}.", page=None)

    if re.search(r"\bhow many\b.*\b(?:identifiers?|clues?|indicators?)\b", low):
        with db() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM identifiers").fetchone()["n"]
        return _out(f"{n} identifier{'s' if n != 1 else ''} recorded across all conversations.", page=None)

    if re.fullmatch(r"(?:help|what can you do|what are your commands|show commands|commands)", low):
        return _out("I can open pages, view or pause a conversation, approve or resume the AI with your confirmation, "
                    "take a dictated manual reply, read the last message, give status, scroll, and download reports.",
                    page=None)

    if re.match(r"^(?:hi|hello|hey|good (?:morning|afternoon|evening))\b", low):
        return _out("Hello, investigator. All systems are running.", page=None)
    if re.match(r"^(?:thanks|thank you)\b", low):
        return _out("You are welcome.", page=None)
    if re.match(r"^how are you\b", low):
        return _out("All systems are operational.", page=None)
    if re.search(r"\b(?:what(?:'s| is)? (?:the )?time|what time is it|current time)\b", low):
        return _out("It is " + datetime.now().strftime("%I:%M %p").lstrip("0") + ".", page=None)
    if re.search(r"\b(?:today'?s date|what(?:'s| is)? (?:the )?(?:date|day)|which day)\b", low):
        return _out("Today is " + datetime.now().strftime("%A, %d %B %Y") + ".", page=None)

    m = re.match(r"^ask (?:the )?(?:ai|model|aegis)[:,]?\s+(.+)$", raw, re.I | re.S)
    if m:
        return _out(ask_ai(m.group(1).strip()), page=None)
    return None


def fallback_reply(text):
    """Called after quick navigation and before the slow AI path. None means 'send it to the AI'."""
    if LLM_HINT.search(text or ""):
        return None
    return _out("That is outside what I handle. I can open pages, manage conversations, take dictated replies "
                "and read your evidence. For a general question, say: ask AI, then your question.", page=None)


def ask_ai(question):
    try:
        r = requests.post(OLLAMA_URL, json={
            "model": FAST_MODEL, "stream": False, "keep_alive": "60m",
            "options": {"num_predict": 70, "num_ctx": 1024, "temperature": 0.3},
            "messages": [{"role": "system", "content": "You are Aegis, a concise assistant for police cybercrime "
                                                         "investigators. Answer in at most two short sentences."},
                         {"role": "user", "content": question}]}, timeout=15)
        return (r.json().get("message", {}).get("content") or "").strip() or "I have no answer for that."
    except requests.exceptions.Timeout:
        return "The local model is busy. Please try again in a moment."
    except Exception:
        return "The local AI is not available. Please check that Ollama is running."


def warmup():
    """Load both models into memory at start-up, so the first command is not slow."""
    for model in (FAST_MODEL, MAIN_MODEL):
        try:
            requests.post(OLLAMA_URL, json={"model": model, "stream": False, "keep_alive": "60m",
                                            "options": {"num_predict": 1},
                                            "messages": [{"role": "user", "content": "hi"}]}, timeout=180)
        except Exception:
            pass