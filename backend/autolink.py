import re
import urllib.parse

from db import db, audit, now


def _handles(text):
    return [p for p in re.split(r"[,;\s]+", text or "") if p]


def _handle_key(h):
    return h.strip().lower().lstrip("@")


def _phone_key(v):
    d = re.sub(r"\D", "", v or "")
    return d[-10:] if len(d) >= 10 else ""


def _domain_key(v):
    v = (v or "").strip().lower()
    if not v:
        return ""
    u = v if v.startswith("http") else "http://" + v
    host = urllib.parse.urlparse(u).netloc
    return host.removeprefix("www.") if "." in host else ""


def check_conversation(conv_id):
    created = []
    with db() as c:
        conv = c.execute("SELECT * FROM conversations WHERE id=?", (conv_id,)).fetchone()
        if not conv:
            return
        cases = c.execute("SELECT case_ref, suspect_handle, suspect_url FROM cases WHERE status='open'").fetchall()
        idents = c.execute("SELECT type, value FROM identifiers WHERE conversation_id=? "
                           "AND classification NOT LIKE 'Unverified%'", (conv_id,)).fetchall()
        known = {r["case_ref"]: r["status"] for r in c.execute(
            "SELECT case_ref, status FROM case_suggestions WHERE conversation_id=?", (conv_id,))}

        my_handles, my_phones, my_domains = set(), set(), set()
        if conv["platform"] == "WhatsApp":
            my_phones.add(_phone_key(conv["chat_id"]))
        else:
            my_handles.add(_handle_key(conv["username"] or ""))
        for i in idents:
            if i["type"] == "telegram_username":
                my_handles.add(_handle_key(i["value"]))
            elif i["type"] == "phone":
                my_phones.add(_phone_key(i["value"]))
            elif i["type"] == "url":
                my_domains.add(_domain_key(i["value"]))
        my_handles.discard("")
        my_phones.discard("")
        my_domains.discard("")

        for cs in cases:
            if cs["case_ref"] == conv["case_ref"]:
                continue
            text = cs["suspect_handle"] or ""
            case_handles = {_handle_key(h) for h in _handles(text)} - {""}
            case_phones = {_phone_key(p) for p in re.findall(r"\+?\d[\d\s-]{8,}\d", text)} - {""}
            case_domains = {_domain_key(cs["suspect_url"])} - {""}

            reasons = []
            for h in sorted(my_handles & case_handles):
                reasons.append(f"Account handle '@{h}' exactly matches the suspect handle recorded in the case.")
            for p in sorted(my_phones & case_phones):
                reasons.append(f"Phone number {p} appears in this conversation and in the case's suspect details.")
            for d in sorted(my_domains & case_domains):
                reasons.append(f"Domain '{d}' was disclosed in this conversation and matches the suspect URL in the case.")
            if not reasons:
                continue

            reason = " ".join(reasons)
            status = known.get(cs["case_ref"])
            if status is None:
                c.execute("INSERT INTO case_suggestions (conversation_id, case_ref, reason, status, created_at) "
                          "VALUES (?,?,?,?,?)", (conv_id, cs["case_ref"], reason, "Pending", now()))
                created.append((cs["case_ref"], reason))
            elif status == "Pending":
                c.execute("UPDATE case_suggestions SET reason=? WHERE conversation_id=? AND case_ref=?",
                          (reason, conv_id, cs["case_ref"]))
    for ref, reason in created:
        audit("system", "case_link_suggested", f"conversation {conv_id} -> case {ref}: {reason}")