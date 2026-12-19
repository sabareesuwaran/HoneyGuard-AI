import json
import re
import urllib.parse

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db import db, audit, now

router = APIRouter()
OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "qwen2.5:3b"

CATEGORIES = [
    "Online investment / trading fraud", "Fake employment / recruitment scam", "Task-based scam",
    "Fraudulent e-commerce", "Customer-care impersonation", "Loan / financial-service fraud",
    "Other online financial fraud", "Insufficient information",
]
KEYWORDS = {
    "Online investment / trading fraud": ["invest", "returns", "profit", "trading", "crypto", "stock", "bitcoin", "guaranteed"],
    "Fake employment / recruitment scam": ["job", "salary", "hiring", "recruit", "work from home", "registration fee", "offer letter"],
    "Task-based scam": ["task", "like and subscribe", "rating", "commission", "per task", "youtube"],
    "Fraudulent e-commerce": ["order", "delivery", "discount", "cash on delivery", "advance payment", "shipping", "product"],
    "Customer-care impersonation": ["customer care", "helpline", "kyc", "anydesk", "teamviewer", "account blocked", "support"],
    "Loan / financial-service fraud": ["loan", "processing fee", "emi", "credit score", "instant approval", "interest rate"],
}
PAYMENT_WORDS = ["upi", "send money", "pay ", "transfer", "advance", "fee", "deposit", "wallet", "bank account", "gift card", "otp"]

SYSTEM = f"""You assist police cybercrime investigators. Analyse the chat transcript.
Lines marked CONTACT come from the suspect account. INVESTIGATOR-AI lines are our own test persona.
Return JSON only, with these keys:
- category: one of {CATEGORIES}
- confidence: "low", "medium" or "high"
- summary: two short sentences on what the contact offers or asks
- reasons: list of {{"message_id": number, "why": short reason}} (CONTACT messages only)
- payment_requests: list of {{"message_id": number, "what": short description}}
- contradictions: list of {{"message_ids": [number, number], "what": short description}}
- claims: list of {{"type": "name" | "location" | "organisation" | "scheme", "value": text, "message_id": number}}
- questions: list of unresolved questions for the investigator
Rules: use only message numbers that appear in the transcript. Include only what the CONTACT explicitly said.
Never guess a real person's identity. If unsure, use the category "Insufficient information"."""


def norm(kind, value):
    v = value.strip().lower()
    if kind == "phone":
        return re.sub(r"\D", "", v)[-10:]
    if kind == "url":
        u = v if v.startswith("http") else "http://" + v
        return urllib.parse.urlparse(u).netloc.removeprefix("www.")
    return v


def exact_matches(c, cid):
    mine = c.execute("SELECT * FROM identifiers WHERE conversation_id=? "
                     "AND classification NOT LIKE 'Unverified%'", (cid,)).fetchall()
    others = c.execute(
        "SELECT i.*, cv.platform, cv.username, cv.case_ref FROM identifiers i "
        "JOIN conversations cv ON cv.id=i.conversation_id "
        "WHERE i.conversation_id<>? AND i.classification NOT LIKE 'Unverified%'", (cid,)).fetchall()
    out = []
    for m in mine:
        key = (m["type"], norm(m["type"], m["value"]))
        for o in others:
            if (o["type"], norm(o["type"], o["value"])) == key:
                out.append({"type": m["type"], "value": m["value"], "my_message_id": m["message_id"],
                            "other_conversation": o["conversation_id"], "other_platform": o["platform"],
                            "other_account": o["username"], "other_case": o["case_ref"],
                            "other_message_id": o["message_id"]})
    return out


def to_int(v):
    try:
        return int(re.sub(r"\D", "", str(v)))
    except ValueError:
        return None


def rule_scan(msgs):
    scores, hits, pay = {}, {}, []
    for m in msgs:
        if m["direction"] != "in":
            continue
        t = m["text"].lower()
        for cat, words in KEYWORDS.items():
            for w in words:
                if w in t:
                    scores[cat] = scores.get(cat, 0) + 1
                    lst = hits.setdefault(cat, [])
                    if m["id"] not in [h["message_id"] for h in lst]:
                        lst.append({"message_id": m["id"], "why": f"mentions '{w}'"})
        if any(w in t for w in PAYMENT_WORDS):
            pay.append({"message_id": m["id"], "what": "message mentions a payment or fee"})
    best = max(scores, key=scores.get) if scores else None
    return best, (hits.get(best, []) if best else []), pay


def llm_analyse(msgs):
    lines = []
    for m in msgs[-30:]:
        who = "CONTACT" if m["direction"] == "in" else "INVESTIGATOR-AI"
        lines.append(f"[#{m['id']}] {who}: {m['text'][:300]}")
    r = requests.post(OLLAMA_URL, json={
        "model": MODEL, "stream": False, "format": "json", "keep_alive": "60m",
        "options": {"num_predict": 500, "num_ctx": 3072, "temperature": 0.1},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": "\n".join(lines)}]}, timeout=420)
    return json.loads(r.json()["message"]["content"])


def clean(data, valid):
    def keep(items):
        out = []
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict):
                mid = to_int(it.get("message_id"))
                if mid in valid:
                    out.append({**it, "message_id": mid})
        return out

    reasons = keep(data.get("reasons"))
    pays = keep(data.get("payment_requests"))
    claims = [c for c in keep(data.get("claims")) if str(c.get("value", "")).strip()]
    contr = []
    for it in data.get("contradictions") or []:
        if isinstance(it, dict):
            raw = it.get("message_ids")
            raw = raw if isinstance(raw, list) else []
            ids = [x for x in (to_int(i) for i in raw) if x in valid]
            if len(ids) >= 2 and it.get("what"):
                contr.append({"message_ids": ids, "what": str(it["what"])})
    qs = [q for q in (data.get("questions") or []) if isinstance(q, str)][:5]
    return reasons, pays, claims, contr, qs


@router.post("/analysis/{cid}/run")
def run_analysis(cid: int):
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        if not conv:
            raise HTTPException(404, "Conversation not found")
        msgs = [dict(r) for r in c.execute(
            "SELECT id, direction, text, ts FROM messages WHERE conversation_id=? ORDER BY id", (cid,))]
        have = {r["type"] for r in c.execute("SELECT type FROM identifiers WHERE conversation_id=?", (cid,))}
    incoming = [m for m in msgs if m["direction"] == "in"]
    if not incoming:
        raise HTTPException(400, "No incoming messages to analyse")

    rule_cat, rule_hits, rule_pay = rule_scan(msgs)
    valid = {m["id"] for m in incoming}
    source = "local AI model + keyword rules"
    try:
        data = llm_analyse(msgs)
    except Exception as e:
        audit("system", "ai_error", f"analysis: {e}")
        data, source = {}, "keyword rules only (AI model unavailable)"

    reasons, pays, claims, contr, questions = clean(data, valid)
    category = data.get("category") if data.get("category") in CATEGORIES else None
    confidence = str(data.get("confidence", "low")).lower()
    if confidence not in ("low", "medium", "high"):
        confidence = "low"
    if not category:
        category, confidence = rule_cat or "Insufficient information", "low"
    elif rule_cat and rule_cat != category:
        confidence = "low"
        questions.append(f"The AI chose '{category}' but keyword rules suggest '{rule_cat}'. Please review.")
    if not reasons and category == rule_cat:
        reasons = rule_hits[:5]
    if not pays:
        pays = rule_pay[:5]
    if not have & {"upi_id", "bank_account", "crypto_wallet"}:
        questions.append("No payment identifier has been disclosed yet.")
    if "url" not in have:
        questions.append("No website or domain has been disclosed yet.")
    if not have & {"phone", "email"}:
        questions.append("No phone number or email has been disclosed yet.")

    findings = {"source": source, "rule_category": rule_cat, "reasons": reasons,
                "payment_requests": pays, "contradictions": contr, "claims": claims,
                "questions": questions}
    summary = str(data.get("summary", "")).strip()[:600] or "No AI summary available."
    with db() as c:
        c.execute(
            "INSERT INTO analyses (conversation_id, category, confidence, summary, findings, status, created_at) "
            "VALUES (?,?,?,?,?,'Pending',?) ON CONFLICT(conversation_id) DO UPDATE SET "
            "category=excluded.category, confidence=excluded.confidence, summary=excluded.summary, "
            "findings=excluded.findings, status='Pending', created_at=excluded.created_at",
            (cid, category, confidence, summary, json.dumps(findings), now()))
        c.execute("DELETE FROM identifiers WHERE conversation_id=? AND classification='Unverified claim'", (cid,))
        for cl in claims:
            c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                      "VALUES (?,?,?,?,?)",
                      (cid, cl["message_id"], "claimed_" + str(cl.get("type", "other"))[:20],
                       str(cl["value"]).strip()[:200], "Unverified claim"))
    audit("ai", "analysis_completed", f"conversation {cid}: {category} ({confidence})")
    return {"category": category, "confidence": confidence}


@router.get("/profile/{cid}")
def profile(cid: int):
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        if not conv:
            raise HTTPException(404, "Conversation not found")
        ids = [dict(r) for r in c.execute("SELECT * FROM identifiers WHERE conversation_id=? ORDER BY id", (cid,))]
        msgs = {r["id"]: {"text": r["text"], "ts": r["ts"], "direction": r["direction"]}
                for r in c.execute("SELECT id, text, ts, direction FROM messages WHERE conversation_id=?", (cid,))}
        an = c.execute("SELECT * FROM analyses WHERE conversation_id=?", (cid,)).fetchone()
        matches = exact_matches(c, cid)
    analysis = None
    if an:
        analysis = dict(an)
        analysis["findings"] = json.loads(an["findings"])
    return {"conversation": dict(conv), "identifiers": ids, "messages": msgs,
            "analysis": analysis, "matches": matches}


class VerifyIn(BaseModel):
    decision: str
    remarks: str = ""


@router.post("/analysis/{cid}/verify")
def verify_analysis(cid: int, body: VerifyIn):
    if body.decision not in ("Pending", "Accepted", "Rejected"):
        raise HTTPException(400, "Invalid decision")
    with db() as c:
        c.execute("UPDATE analyses SET status=?, remarks=? WHERE conversation_id=?",
                  (body.decision, body.remarks, cid))
    audit("investigator", f"classification_{body.decision.lower()}", f"conversation {cid}")
    return {"status": body.decision}


@router.post("/identifiers/{iid}/verify")
def verify_identifier(iid: int, body: VerifyIn):
    if body.decision not in ("Pending", "Accepted", "Rejected"):
        raise HTTPException(400, "Invalid decision")
    with db() as c:
        c.execute("UPDATE identifiers SET verification=? WHERE id=?", (body.decision, iid))
    audit("investigator", f"identifier_{body.decision.lower()}", f"identifier {iid}")
    return {"status": body.decision}