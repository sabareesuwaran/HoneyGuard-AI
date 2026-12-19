import json
import re
import sqlite3
import time
import urllib.parse
from autolink import check_conversation
from analysis import router as analysis_router
from reports import router as reports_router
from webroutes import router as web_router, web_status
from db import db, audit, init_db, now, get_setting, set_setting
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from db import db, audit, init_db, now
from telegram_connector import start_polling, send, conv_status, status as telegram_status
import requests
from extractor import extract
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
CONV_CMD = re.compile(
    r"\b(approve|resume|pause|stop)\b\s+(?:the\s+)?(?:conversation|chat)\s*#?(\d+)", re.I)

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "qwen2.5:3b"


PAGES = ["AI Command Centre","Cases","Profiles" ,"Dashboard", "URL Intelligence",
         "Message Intelligence", "Intelligence", "Investigations", "Evidence Reports", "Web Engagements"]
ACTIONS = ["navigate", "chat", "analyze_url", "analyze_message",
           "create_case", "engage_account"]
NEEDS_APPROVAL = {"analyze_url", "analyze_message", "create_case", "engage_account"}

SYSTEM_PROMPT = f"""You are HoneyGuard AI, a command assistant for police cybercrime investigators.
Convert the investigator's command into JSON with these keys:
- action: one of {ACTIONS}
- page: one of {PAGES} (only for navigate, else "")
- target: the URL, account, or case reference mentioned (else "")
- objective: short description of what to do (else "")
- reply: one short sentence to the investigator.
Use "navigate" to open a page, "chat" for general questions, and the other actions for tasks.
Never invent targets. Respond with JSON only."""


@asynccontextmanager
async def lifespan(app):
    init_db()
    start_polling()
    yield


app = FastAPI(title="HoneyGuard AI", version="1.0.0", lifespan=lifespan)

app.include_router(analysis_router)
app.include_router(reports_router)
app.include_router(web_router)
class CommandIn(BaseModel):
    text: str


@app.get("/")
def home():
    return {"project": "HoneyGuard AI", "status": "Running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/command")
def command(body: CommandIn):
    audit("investigator", "command", body.text)
    m = CONV_CMD.search(body.text)
    if m:
        op, cid = m.group(1).lower(), int(m.group(2))
        if op in ("pause", "stop"):
            new_status = "paused" if op == "pause" else "completed"
            with db() as c:
                c.execute("UPDATE conversations SET status=? WHERE id=?", (new_status, cid))
            audit("investigator", op, f"conversation {cid} via command")
            return {"reply": f"Conversation {cid} is now {new_status}. AI replies stopped.",
                    "page": "Conversations", "action": None}
        with db() as c:
            cur = c.execute(
                "INSERT INTO actions (command, action, target, objective, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (body.text, f"{op}_conversation", str(cid),
                 f"Allow the AI to engage in conversation {cid}", "pending", now()))
            act = {"id": cur.lastrowid, "action": f"{op}_conversation",
                   "target": str(cid),
                   "objective": f"Allow the AI to engage in conversation {cid}"}
        return {"reply": f"Ready to {op} conversation {cid}. Awaiting your approval.",
                "page": "Conversations", "action": act}
    page = quick_nav(body.text)
    if page:
        audit("system", "quick_navigation", page)
        return {"reply": f"Opening {page}.", "page": page, "action": None}
    try:
        r = requests.post(OLLAMA_URL, json={
            "model": MODEL,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": body.text},
            ],
        }, timeout=120)
        r.raise_for_status()
        parsed = json.loads(r.json()["message"]["content"])
    except requests.exceptions.ConnectionError:
        return {"reply": "Local AI is offline. Please start Ollama.", "page": None, "action": None}
    except Exception as e:
        audit("system", "ai_error", str(e))
        return {"reply": "I could not understand that. Please rephrase.", "page": None, "action": None}

    action = parsed.get("action", "chat")
    if action not in ACTIONS:
        action = "chat"
    page = parsed.get("page") if parsed.get("page") in PAGES else None
    reply = parsed.get("reply", "Understood.")
    audit("ai", "decision", json.dumps(parsed))

    action_out = None
    if action in NEEDS_APPROVAL:
        with db() as c:
            cur = c.execute(
                "INSERT INTO actions (command, action, target, objective, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (body.text, action, parsed.get("target", ""), parsed.get("objective", ""),
                 "pending", datetime.now().isoformat(timespec="seconds")))
            action_out = {"id": cur.lastrowid, "action": action,
                          "target": parsed.get("target", ""),
                          "objective": parsed.get("objective", "")}
        reply += " This action needs your approval."

    return {"reply": reply, "page": page if action == "navigate" else None, "action": action_out}


def set_status(action_id: int, status: str):
    with db() as c:
        row = c.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Action not found")
        c.execute("UPDATE actions SET status=? WHERE id=?", (status, action_id))
        if status == "approved" and row["action"] in ("approve_conversation", "resume_conversation"):
            c.execute("UPDATE conversations SET status='active' WHERE id=?", (int(row["target"]),))
    audit("investigator", status, f"action {action_id}: {row['action']} -> {row['target']}")
    return {"id": action_id, "status": status}
QUICK_NAV = [
    ("Platforms", ["platform", "integration", "connected account"]),
    ("Conversations", ["conversation", "live chat", "honeypot"]),
    ("Dashboard", ["dashboard", "overview"]),
    ("Web Engagements", ["web engagement", "e-commerce", "ecommerce", "online shop", "browser agent"]),
    ("Cases", ["new case", "create case", "open case", "case file"]),
    ("Investigations", ["investigation", "cases", "case list"]),
    ("Evidence Reports", ["report", "evidence"]),
    ("URL Intelligence", ["url intelligence"]),
    ("Message Intelligence", ["message intelligence"]),
    ("Intelligence", ["intelligence", "correlation", "matches", "link analysis"]),
    ("AI Command Centre", ["go home", "home"]),
]
TASK_WORDS = ["analyze", "analyse", "http", "www.", "@"]
ENGAGE_RE = re.compile(r"\bengage\b", re.I)

def quick_nav(text):
    t = text.lower()
    if any(w in t for w in TASK_WORDS) or ENGAGE_RE.search(t):
        return None
    for page, words in QUICK_NAV:
        if any(w in t for w in words):
            return page
    return None

@app.post("/actions/{action_id}/approve")
def approve(action_id: int):
    return set_status(action_id, "approved")


@app.post("/actions/{action_id}/reject")
def reject(action_id: int):
    return set_status(action_id, "rejected")


@app.get("/audit")
def get_audit():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100")]
@app.get("/integrations")
def integrations():
    planned = ["WhatsApp", "Facebook Messenger", "Instagram", "X (Twitter)"]
    return [telegram_status(), web_status()] + [
        {"platform": p, "status": "Pending Approval", "detail": "Connector not implemented yet"}
        for p in planned]


@app.get("/conversations")
def list_conversations():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM conversations ORDER BY id DESC")]


@app.get("/conversations/{cid}")
def conversation_detail(cid: int):
    with db() as c:
        msgs = [dict(r) for r in c.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (cid,))]
        ids = [dict(r) for r in c.execute("SELECT * FROM identifiers WHERE conversation_id=? ORDER BY id", (cid,))]
    return {"messages": msgs, "identifiers": ids}


class ManualMsg(BaseModel):
    text: str


@app.post("/conversations/{cid}/send")
def manual_send(cid: int, body: ManualMsg):
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        if not conv:
            raise HTTPException(404, "Conversation not found")
        c.execute("UPDATE conversations SET status='paused' WHERE id=?", (cid,))
    audit("investigator", "manual_takeover", f"conversation {cid}")
    ok = send(cid, conv["chat_id"], body.text, "investigator")
    return {"sent": ok}


def norm(kind, value):
    v = value.strip().lower()
    if kind == "phone":
        return re.sub(r"\D", "", v)[-10:]
    if kind == "url":
        u = v if v.startswith("http") else "http://" + v
        return urllib.parse.urlparse(u).netloc.removeprefix("www.")
    return v


@app.get("/correlations")
def correlations():
    with db() as c:
        rows = c.execute(
            "SELECT i.type, i.value, i.conversation_id AS cid, i.message_id, "
            "cv.platform, cv.username, cv.case_ref "
            "FROM identifiers i JOIN conversations cv ON cv.id=i.conversation_id").fetchall()
        decided = {r["key"]: r["status"] for r in c.execute("SELECT key, status FROM links")}

    exact, weak = {}, {}
    for r in rows:
        exact.setdefault((r["type"], norm(r["type"], r["value"])), []).append(r)
        if r["type"] == "upi_id" and "@" in r["value"]:
            weak.setdefault(r["value"].split("@")[0].lower(), []).append(r)

    out = []

    def add(strength, kind, label, group):
        convs = {}
        for g in group:
            convs.setdefault(g["cid"], g)
        if len(convs) < 2:
            return
        key = f"{strength}|{kind}|{label}"
        out.append({
            "key": key, "strength": strength, "type": kind, "value": label,
            "status": decided.get(key, "Pending"),
            "conversations": [{"id": g["cid"], "platform": g["platform"], "username": g["username"],
                               "case_ref": g["case_ref"], "message_id": g["message_id"],
                               "raw_value": g["value"]} for g in convs.values()]})

    for (kind, val), group in exact.items():
        add("exact", kind, val, group)
    for name, group in weak.items():
        if len({g["value"].lower() for g in group}) > 1:
            add("weak", "upi_username", name, group)
    return out


class DecisionIn(BaseModel):
    key: str
    decision: str


@app.post("/correlations/decide")
def decide(body: DecisionIn):
    if body.decision not in ("Accepted", "Rejected"):
        raise HTTPException(400, "Decision must be Accepted or Rejected")
    with db() as c:
        c.execute("INSERT INTO links (key, status, decided_at) VALUES (?,?,?) "
                  "ON CONFLICT(key) DO UPDATE SET status=excluded.status, decided_at=excluded.decided_at",
                  (body.key, body.decision, now()))
    audit("investigator", f"link_{body.decision.lower()}", body.key)
    return {"key": body.key, "status": body.decision}


class SimIn(BaseModel):
    username: str
    text: str


@app.post("/dev/simulate")
def simulate(body: SimIn):
    chat_id = f"sim-{body.username}"
    with db() as c:
        conv = c.execute("SELECT id FROM conversations WHERE platform='Simulated (test)' AND chat_id=?",
                         (chat_id,)).fetchone()
        if conv:
            cid = conv["id"]
        else:
            cur = c.execute(
                "INSERT INTO conversations (platform, chat_id, username, case_ref, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                ("Simulated (test)", chat_id, body.username,
                 get_setting("active_case", "UNASSIGNED"), "completed", now()))
            cid = cur.lastrowid
        cur = c.execute(
            "INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
            "VALUES (?,?,?,?,?,?)",
            (cid, "in", f"sim-{int(time.time() * 1000)}", body.text, now(), body.username))
        mid = cur.lastrowid
        for kind, value in extract(body.text):
            c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                      "VALUES (?,?,?,?,?)", (cid, mid, kind, value, "Directly observed identifier"))
    audit("system", "simulated_message", f"{body.username}: test data, not a live integration")
    check_conversation(cid)
    return {"conversation_id": cid}


@app.get("/case-suggestions")
def case_suggestions():
    with db() as c:
        rows = c.execute(
            "SELECT s.id, s.conversation_id, s.case_ref, s.reason, cv.platform, cv.username, "
            "cv.case_ref AS current_case FROM case_suggestions s "
            "JOIN conversations cv ON cv.id=s.conversation_id "
            "WHERE s.status='Pending' ORDER BY s.id DESC").fetchall()
    return [dict(r) for r in rows]


class SuggestDecision(BaseModel):
    decision: str


@app.post("/case-suggestions/{sid}/decide")
def decide_suggestion(sid: int, body: SuggestDecision):
    if body.decision not in ("Accepted", "Rejected"):
        raise HTTPException(400, "Decision must be Accepted or Rejected")
    with db() as c:
        s = c.execute("SELECT * FROM case_suggestions WHERE id=?", (sid,)).fetchone()
        if not s:
            raise HTTPException(404, "Suggestion not found")
        c.execute("UPDATE case_suggestions SET status=? WHERE id=?", (body.decision, sid))
        if body.decision == "Accepted":
            c.execute("UPDATE conversations SET case_ref=? WHERE id=?", (s["case_ref"], s["conversation_id"]))
    audit("investigator", f"case_link_{body.decision.lower()}",
          f"conversation {s['conversation_id']} -> case {s['case_ref']}")
    return {"status": body.decision}


@app.post("/conversations/{cid}/{op}")
def assign_case(cid: int, op: str):
    mapping = {"approve": "active", "pause": "paused", "resume": "active", "stop": "completed"}
    if op not in mapping:
        raise HTTPException(400, "Unknown operation")
    with db() as c:
        c.execute("UPDATE conversations SET status=? WHERE id=?", (mapping[op], cid))
    audit("investigator", op, f"conversation {cid}")
    return {"id": cid, "status": mapping[op]}


class CaseIn(BaseModel):
    case_ref: str
    category: str = ""
    suspect_handle: str = ""
    suspect_url: str = ""
    background: str = ""
    prior_refs: str = ""
    objective: str = ""
    platforms: str = ""
    max_ai_messages: int = 20


@app.post("/cases")
def create_case(body: CaseIn):
    ref = body.case_ref.strip()
    if not ref:
        raise HTTPException(400, "Case reference is required")
    try:
        with db() as c:
            c.execute(
                "INSERT INTO cases (case_ref, category, suspect_handle, suspect_url, background, "
                "prior_refs, objective, platforms, max_ai_messages, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ref, body.category, body.suspect_handle, body.suspect_url, body.background,
                 body.prior_refs, body.objective, body.platforms, body.max_ai_messages, now()))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This case reference already exists")
    audit("investigator", "case_created", f"{ref} ({body.category}) scope: {body.platforms}, max {body.max_ai_messages} AI messages")
    if not get_setting("active_case"):
        set_setting("active_case", ref)
    with db() as c:
        conv_ids = [r["id"] for r in c.execute("SELECT id FROM conversations")]
    for cid_ in conv_ids:
        check_conversation(cid_)
    return {"case_ref": ref}


@app.get("/cases")
def list_cases():
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM cases ORDER BY id DESC")]
    return {"active": get_setting("active_case"), "cases": rows}


@app.post("/cases/{ref}/activate")
def activate_case(ref: str):
    set_setting("active_case", ref)
    audit("investigator", "case_activated", ref)
    return {"active": ref}


class AssignIn(BaseModel):
    case_ref: str


@app.post("/conversations/{cid}/assign")
def assign_case(cid: int, body: AssignIn):
    with db() as c:
        c.execute("UPDATE conversations SET case_ref=? WHERE id=?", (body.case_ref, cid))
    audit("investigator", "assign_case", f"conversation {cid} -> {body.case_ref}")
    return {"ok": True}