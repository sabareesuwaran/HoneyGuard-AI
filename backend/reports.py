import csv
import hashlib
import re
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from analysis import exact_matches
from db import db, audit, now

router = APIRouter()
REPORT_DIR = Path(__file__).resolve().parent.parent / "reports"

FONT = "Helvetica"
_nirmala = Path("C:/Windows/Fonts/Nirmala.ttf")  # supports Tamil and Hindi text in the PDF
if _nirmala.exists():
    pdfmetrics.registerFont(TTFont("Body", str(_nirmala)))
    FONT = "Body"

FOLLOWUP = {
    "upi_id": "Request account-holder and transaction details for UPI ID {v} from the bank or payment provider through proper legal process.",
    "phone": "Request subscriber details for {v} from the telecom operator through legal process.",
    "url": "Check domain registration and hosting details for {v}; consider a blocking or takedown request.",
    "email": "Request registration details for {v} from the email provider through legal process.",
    "crypto_wallet": "Trace wallet {v} with blockchain-analysis tools and notify the relevant exchanges.",
    "bank_account": "Request account details and a hold on account {v} from the bank through proper channels.",
    "telegram_username": "Preserve the profile {v} and request platform records through legal process.",
}
ID_HEADERS = ["case_reference", "conversation_id", "platform", "account", "identifier_id", "type", "value",
              "classification", "verification", "source_message_id", "source_message_text", "exported_at"]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(ref):
    with db() as c:
        case = c.execute("SELECT * FROM cases WHERE case_ref=?", (ref,)).fetchone()
        convs = [dict(r) for r in c.execute("SELECT * FROM conversations WHERE case_ref=? ORDER BY id", (ref,))]
        for cv in convs:
            cid = cv["id"]
            cv["messages"] = [dict(r) for r in c.execute(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (cid,))]
            cv["identifiers"] = [dict(r) for r in c.execute(
                "SELECT * FROM identifiers WHERE conversation_id=? ORDER BY id", (cid,))]
            a = c.execute("SELECT * FROM analyses WHERE conversation_id=?", (cid,)).fetchone()
            cv["analysis"] = dict(a) if a else None
            cv["matches"] = exact_matches(c, cid)
            cv["web"] = [dict(r) for r in c.execute(
                "SELECT * FROM web_interactions WHERE conversation_id=? ORDER BY run_id, id", (cid,))]
            cv["web_runs"] = [dict(r) for r in c.execute(
                "SELECT * FROM web_runs WHERE conversation_id=? ORDER BY id", (cid,))]
    return (dict(case) if case else None), convs


def identifier_rows(ref, convs, ts):
    rows = []
    for cv in convs:
        mm = {m["id"]: m["text"] for m in cv["messages"]}
        for i in cv["identifiers"]:
            rows.append([ref, cv["id"], cv["platform"], cv["username"], i["id"], i["type"], i["value"],
                         i["classification"], i["verification"], i["message_id"],
                         mm.get(i["message_id"], ""), ts])
    return rows


def message_rows(ref, convs, ts):
    rows = []
    for cv in convs:
        for m in cv["messages"]:
            rows.append([ref, cv["platform"], cv["id"], cv["username"], "ORIGINAL MESSAGE", m["id"],
                         m["platform_msg_id"], m["ts"], "incoming" if m["direction"] == "in" else "outgoing",
                         m["sender"], m["text"], ts])
    return rows


WEB_HEADERS = ["case_reference", "conversation_id", "platform", "website", "run_id", "step", "timestamp",
               "page_url", "action", "detail", "screenshot_file_in_package", "screenshot_sha256",
               "hash_check_at_export", "exported_at"]


def web_rows(ref, convs, ts, folder):
    rows = []
    for cv in convs:
        for w in cv.get("web", []):
            status, pkg = "no screenshot", ""
            w["pkg_path"] = ""
            p = Path(w["screenshot"]) if w["screenshot"] else None
            if p and p.exists():
                status = "match" if sha256_of(p) == w["sha256"] else "MISMATCH"
                dest = folder / "screenshots" / f"run{w['run_id']}_step{w['step']:02d}.png"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest)
                pkg = f"screenshots/{dest.name}"
                w["pkg_path"] = str(dest)
            elif p:
                status = "file missing"
            w["check"] = status
            rows.append([ref, cv["id"], cv["platform"], cv["username"], w["run_id"], w["step"], w["ts"],
                         w["page_url"], w["action"], w["detail"], pkg, w["sha256"], status, ts])
    return rows


MSG_HEADERS = ["case_reference", "platform", "conversation_id", "account", "record_type", "record_id",
               "platform_message_id", "timestamp", "direction", "sender", "text", "exported_at"]


def write_csv(path, headers, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def write_xlsx(path, ref, convs, ts, wrows):
    wb = Workbook()
    state = {"first": True}

    def sheet(title, headers, rows):
        ws = wb.active if state["first"] else wb.create_sheet()
        state["first"] = False
        ws.title = title
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DBEAFE")
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col[:60])
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 12), 60)

    sheet("Identifiers", ID_HEADERS, identifier_rows(ref, convs, ts))
    sheet("Conversations", ["conversation_id", "platform", "account", "status", "case_reference", "messages"],
          [[cv["id"], cv["platform"], cv["username"], cv["status"], cv["case_ref"], len(cv["messages"])]
           for cv in convs])
    sheet("AI classifications",
          ["conversation_id", "platform", "account", "suggested_category (AI inference)", "confidence",
           "investigator_verification", "investigator_remarks", "summary"],
          [[cv["id"], cv["platform"], cv["username"], a["category"], a["confidence"], a["status"],
            a["remarks"], a["summary"]] for cv in convs for a in [cv["analysis"]] if a])
    sheet("Shared indicators",
          ["conversation_id", "type", "value", "also_in_conversation", "platform", "account", "case", "note"],
          [[cv["id"], m["type"], m["value"], m["other_conversation"], m["other_platform"],
            m["other_account"], m["other_case"], "exact match - investigative lead, not proof of identity"]
           for cv in convs for m in cv["matches"]])
    sheet("Original messages", MSG_HEADERS, message_rows(ref, convs, ts))
    if wrows:
        sheet("Web interactions", WEB_HEADERS, wrows)
    wb.save(path)


def build_pdf(path, ref, case, convs, hashes, ts):
    case = case or {}
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["BodyText"], fontName=FONT, fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5)
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=18)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, spaceBefore=10)

    def P(t, s=body):
        return Paragraph(escape("" if t is None else str(t)), s)

    def table(rows, widths):
        t = Table([[P(c, small) for c in r] for r in rows], colWidths=[w * mm for w in widths], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dbeafe"))]))
        return t

    S = [P("HoneyGuard AI - Investigation Report", h1)]
    S.append(table([["Field", "Value"],
                    ["Case reference", ref], ["Suspected category", case.get("category", "-")],
                    ["Suspect handle", case.get("suspect_handle", "-")], ["Suspect URL", case.get("suspect_url", "-")],
                    ["Background", case.get("background", "-")], ["Previous references", case.get("prior_refs", "-")],
                    ["Engagement objective", case.get("objective", "-")],
                    ["Permitted platforms", case.get("platforms", "-")],
                    ["AI message limit", case.get("max_ai_messages", "-")], ["Report exported", ts]],
                   [45, 135]))
    S.append(Spacer(1, 6))
    S.append(P("Notice: classifications, claims and account associations in this report are AI-assisted investigative "
               "leads. They are not proof and must be verified by an investigator before any action is taken."))

    S.append(P("1. Platforms and accounts", h2))
    S.append(table([["Conv.", "Platform", "Account", "Status", "Messages"]] +
                   [[cv["id"], cv["platform"], "@" + str(cv["username"]), cv["status"], len(cv["messages"])]
                    for cv in convs], [15, 45, 50, 40, 30]))

    S.append(P("2. Conversation summaries, timelines and classifications", h2))
    for cv in convs:
        msgmap = {m["id"]: m for m in cv["messages"]}
        S.append(P(f"Conversation #{cv['id']} - {cv['platform']} - @{cv['username']}", h2))
        a = cv["analysis"]
        if a:
            f = __import__("json").loads(a["findings"])
            S.append(P(f"Suggested category (AI inference): {a['category']} | confidence: {a['confidence']} | "
                       f"investigator verification: {a['status']}"))
            S.append(P(f"Summary: {a['summary']}"))
            if a["remarks"]:
                S.append(P(f"Investigator remarks: {a['remarks']}"))
            if f["reasons"]:
                S.append(table([["Msg ref", "Why it supports the classification", "Original message"]] +
                               [[f"#{r['message_id']}", r.get("why", ""), msgmap[r["message_id"]]["text"][:250]]
                                for r in f["reasons"] if r["message_id"] in msgmap], [18, 62, 100]))
            if f["payment_requests"]:
                S.append(Spacer(1, 4))
                S.append(table([["Msg ref", "Payment request or fee", "Original message"]] +
                               [[f"#{r['message_id']}", r.get("what", ""), msgmap[r["message_id"]]["text"][:250]]
                                for r in f["payment_requests"] if r["message_id"] in msgmap], [18, 62, 100]))
            if f["contradictions"]:
                S.append(Spacer(1, 4))
                S.append(table([["Msg refs", "Possible contradiction"]] +
                               [[", ".join("#" + str(i) for i in x["message_ids"]), x["what"]]
                                for x in f["contradictions"]], [30, 150]))
        else:
            S.append(P("No AI analysis has been run for this conversation."))
        S.append(Spacer(1, 4))
        rows = [["Ref", "Time", "From", "Message"]]
        for m in cv["messages"][:80]:
            who = "Contact" if m["direction"] == "in" else ("AI" if m["sender"] == "ai" else "Investigator")
            rows.append([f"#{m['id']}", m["ts"], who, m["text"][:300]])
        S.append(table(rows, [14, 36, 24, 106]))
        if len(cv["messages"]) > 80:
            S.append(P(f"Timeline truncated: {len(cv['messages'])} messages exist. See the CSV for all of them.", small))
        if cv.get("web"):
            S.append(P(f"Web interaction log - {cv['username']}", h2))
            for r_ in cv.get("web_runs", []):
                S.append(P(f"Run #{r_['id']}: {r_['url']} | status: {r_['status']} | {r_['detail'] or ''}", small))
            S.append(P("An adaptive browser agent operated this approved website in a controlled browser. Seller "
                       "replies are captured from the visible page text; the screenshot at each step is the "
                       "supporting record, hashed with SHA-256 when it was taken. 'Hash check' compares each "
                       "screenshot file with that recorded hash at export time.", small))
            S.append(Spacer(1, 3))
            wt = [["Run/Step", "Time", "Action", "Page and detail", "Screenshot SHA-256", "Hash check"]]
            for w in cv["web"]:
                wt.append([f"{w['run_id']}/{w['step']}", w["ts"], w["action"],
                           f"{w['page_url']} - {(w['detail'] or '')[:140]}",
                           (w["sha256"] or "-")[:20] + "...", w.get("check", "-")])
            S.append(table(wt, [16, 30, 22, 64, 30, 18]))
            for w in [x for x in cv["web"] if x["action"] == "read_reply" and x.get("pkg_path")][:3]:
                try:
                    iw, ih = ImageReader(w["pkg_path"]).getSize()
                    S.append(Spacer(1, 4))
                    S.append(P(f"Screenshot: run {w['run_id']}, step {w['step']} ({w['ts']})", small))
                    S.append(Image(w["pkg_path"], width=120 * mm, height=120 * mm * ih / iw))
                except Exception:
                    pass

    S.append(P("3. Extracted investigative identifiers", h2))
    id_rows = [["Conv.", "Type", "Value", "Classification", "Verification", "Source"]]
    for cv in convs:
        for i in cv["identifiers"]:
            id_rows.append([cv["id"], i["type"], i["value"], i["classification"], i["verification"],
                            f"msg #{i['message_id']}"])
    S.append(table(id_rows, [12, 30, 55, 36, 25, 22]))

    S.append(P("4. Correlated accounts and shared indicators", h2))
    mrows = [["Conv.", "Type", "Value", "Also appears in", "Note"]]
    for cv in convs:
        for m in cv["matches"]:
            mrows.append([cv["id"], m["type"], m["value"],
                          f"#{m['other_conversation']} ({m['other_platform']}, case {m['other_case']})",
                          "Exact match. A lead, not proof of one person."])
    S.append(table(mrows, [12, 28, 50, 55, 35]) if len(mrows) > 1 else P("No shared indicators found."))

    S.append(P("5. Unverified information requiring further examination", h2))
    urows = [["Conv.", "Item", "Status"]]
    for cv in convs:
        for i in cv["identifiers"]:
            if i["classification"] == "Unverified claim" or i["verification"] == "Pending":
                urows.append([cv["id"], f"{i['type']}: {i['value']}", f"{i['classification']} / {i['verification']}"])
        if cv["analysis"]:
            for q in __import__("json").loads(cv["analysis"]["findings"])["questions"]:
                urows.append([cv["id"], q, "Open question"])
    S.append(table(urows, [12, 125, 43]) if len(urows) > 1 else P("Nothing pending."))

    S.append(P("6. Recommended investigative follow-up", h2))
    seen, steps = set(), []
    for cv in convs:
        for i in cv["identifiers"]:
            tpl = FOLLOWUP.get(i["type"])
            if tpl and (i["type"], i["value"]) not in seen and len(seen) < 12:
                seen.add((i["type"], i["value"]))
                steps.append(tpl.format(v=i["value"]))
    steps += ["Verify every AI-generated classification and association before relying on it.",
              "Preserve the original conversation records exported with this report."]
    for s in steps:
        S.append(P("- " + s))

    S.append(P("7. Evidence integrity", h2))
    S.append(P("The files below were exported together with this report. Their SHA-256 hashes were computed at export "
               "time. This PDF's own hash is recorded in the export log of the application.", small))
    S.append(table([["File", "SHA-256"]] + [[n, h] for n, h in hashes], [55, 125]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(15 * mm, 8 * mm, f"HoneyGuard AI | case {ref} | exported {ts} | AI-assisted leads, not proof")
        canvas.drawRightString(195 * mm, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=15 * mm, bottomMargin=16 * mm).build(S, onFirstPage=footer, onLaterPages=footer)


@router.post("/reports/generate")
def generate(case_ref: str):
    try:
        return _generate(case_ref)
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        audit("system", "report_error", str(e)[:300])
        raise HTTPException(500, f"Report generation failed: {type(e).__name__}: {e}")


def _generate(case_ref: str):
    case, convs = collect(case_ref)
    if not convs:
        raise HTTPException(404, "No conversations are linked to this case")
    ts = now()
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", case_ref)
    folder = REPORT_DIR / f"{safe}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    folder.mkdir(parents=True, exist_ok=True)

    p1, p2 = folder / f"{safe}_original_messages.csv", folder / f"{safe}_identifiers.csv"
    p3, p4 = folder / f"{safe}_intelligence.xlsx", folder / f"{safe}_report.pdf"
    p5 = folder / f"{safe}_web_interactions.csv"

    wrows = web_rows(case_ref, convs, ts, folder)
    write_csv(p1, MSG_HEADERS, message_rows(case_ref, convs, ts))
    write_csv(p2, ID_HEADERS, identifier_rows(case_ref, convs, ts))
    if wrows:
        write_csv(p5, WEB_HEADERS, wrows)
    write_xlsx(p3, case_ref, convs, ts, wrows)
    hashes = [(p.name, sha256_of(p)) for p in (p1, p2, p3)]
    if wrows:
        hashes.append((p5.name, sha256_of(p5)))
    build_pdf(p4, case_ref, case, convs, hashes, ts)

    kinds = [("Original messages (CSV)", p1), ("Extracted identifiers (CSV)", p2),
             ("Structured intelligence (XLSX)", p3)]
    if wrows:
        kinds.append(("Web interaction log (CSV)", p5))
    kinds.append(("Investigation report (PDF)", p4))

    out = []
    with db() as c:
        for kind, p in kinds:
            h = sha256_of(p)
            cur = c.execute("INSERT INTO exports (case_ref, kind, filename, path, sha256, exported_at) "
                            "VALUES (?,?,?,?,?,?)", (case_ref, kind, p.name, str(p), h, ts))
            out.append({"id": cur.lastrowid, "kind": kind, "filename": p.name, "sha256": h, "exported_at": ts})
    audit("investigator", "report_exported",
          f"{case_ref}: {len(out)} files hashed with SHA-256, {len(wrows)} web interaction records")
    return out


@router.get("/reports/cases")
def case_choices():
    with db() as c:
        refs = [r["case_ref"] for r in c.execute("SELECT DISTINCT case_ref FROM conversations") if r["case_ref"]]
        refs += [r["case_ref"] for r in c.execute("SELECT case_ref FROM cases")]
    return sorted(set(refs))


@router.get("/reports/exports")
def list_exports(case_ref: str = ""):
    with db() as c:
        rows = c.execute("SELECT id, case_ref, kind, filename, sha256, exported_at FROM exports "
                         "WHERE case_ref=? ORDER BY id DESC LIMIT 20", (case_ref,)).fetchall()
    return [dict(r) for r in rows]


@router.get("/reports/download/{eid}")
def download(eid: int):
    with db() as c:
        r = c.execute("SELECT * FROM exports WHERE id=?", (eid,)).fetchone()
    if not r or not Path(r["path"]).exists():
        raise HTTPException(404, "File not found")
    return FileResponse(r["path"], filename=r["filename"])


@router.get("/reports/verify/{eid}")
def verify(eid: int):
    with db() as c:
        r = c.execute("SELECT * FROM exports WHERE id=?", (eid,)).fetchone()
    if not r or not Path(r["path"]).exists():
        raise HTTPException(404, "File not found")
    current = sha256_of(r["path"])
    audit("investigator", "integrity_check", f"{r['filename']}: {'match' if current == r['sha256'] else 'MISMATCH'}")
    return {"match": current == r["sha256"], "stored": r["sha256"], "current": current}