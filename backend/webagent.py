import hashlib
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
from pathlib import Path

import requests

from autolink import check_conversation
from db import db, audit, now, get_setting
from extractor import extract
from telegram_connector import PERSONA, OLLAMA_URL, MODEL as CHAT_MODEL

NAV_MODEL = os.getenv("WEBAGENT_MODEL", CHAT_MODEL)
HEADLESS = os.getenv("WEBAGENT_HEADLESS", "0") == "1"
EVIDENCE = Path(__file__).resolve().parent.parent / "evidence" / "web"
PERSONA_NAME = "Karthik"
PERSONA_EMAIL = "karthik.customer@example.com"  # fictitious details for the decoy persona
STEP = [0]

OBSERVE_JS = r"""
() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  document.querySelectorAll('[data-hg-id]').forEach(e => e.removeAttribute('data-hg-id'));
  const sel = 'a[href], button, input, textarea, select, [role=button], [onclick]';
  const out = []; let n = 0;
  for (const e of document.querySelectorAll(sel)) {
    if (!vis(e)) continue;
    const tag = e.tagName.toLowerCase();
    const type = (e.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && type === 'hidden') continue;
    n += 1; e.setAttribute('data-hg-id', String(n));
    const text = ((e.innerText || e.value || '') + '').trim().replace(/\s+/g, ' ').slice(0, 80);
    let lab = '';
    if (e.id) { const l = document.querySelector('label[for="' + e.id + '"]'); if (l) lab = l.innerText; }
    if (!lab && e.closest('label')) lab = e.closest('label').innerText;
    out.push({ id: n, tag: tag, type: type, text: text,
      placeholder: e.getAttribute('placeholder') || '', aria: e.getAttribute('aria-label') || '',
      name: e.getAttribute('name') || '', eid: e.id || '',
      label: (lab || '').trim().replace(/\s+/g, ' ').slice(0, 60), href: e.getAttribute('href') || '' });
  }
  return out;
}
"""

SEND_JS = r"""
(hid) => {
  const el = document.querySelector('[data-hg-id="' + hid + '"]');
  if (!el) return null;
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = e => ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').trim().toLowerCase();
  const sel = 'button, input[type=submit], input[type=button], [role=button]';
  let node = el.closest('form') || el.parentElement;
  for (let d = 0; node && d < 5; d++, node = node.parentElement) {
    const btns = Array.from(node.querySelectorAll(sel)).filter(b => vis(b) && b.getAttribute('data-hg-id'));
    const pref = btns.find(b => /^(send|submit|post|enquire|inquire|ask|reply|go)/.test(label(b))
                                || /send|submit/.test((b.id || '') + ' ' + (b.className || '')));
    if (pref) return pref.getAttribute('data-hg-id');
    if (node.tagName === 'FORM' && btns.length) return btns[0].getAttribute('data-hg-id');
  }
  return null;
}
"""

FORBIDDEN = ("login", "log in", "sign in", "signin", "register", "sign up", "cart", "checkout", "buy now",
             "pay now", "add to", "facebook", "instagram", "twitter", "youtube", "download", "subscribe",
             "newsletter")
KEYS = [("contact seller", 6), ("chat", 5), ("enquir", 4), ("inquir", 4), ("message", 4), ("seller", 3),
        ("contact", 3), ("talk", 3), ("another message", 3), ("view detail", 3), ("item detail", 3),
        ("ask", 2), ("support", 2), ("send", 2), ("details", 2), ("product", 2), ("view", 1), ("item", 1)]
BLOCK_WORDS = ("g-recaptcha", "h-captcha", "hcaptcha", "cf-challenge", "captcha", "verify you are human",
               "are you a robot")


def score(e):
    t = " ".join([e["text"], e["aria"], e["label"], e["placeholder"], e["href"]]).lower()
    return sum(w for k, w in KEYS if k in t)


def candidates(els, host, visited, cur_path):
    out = []
    for e in els:
        if e["tag"] in ("input", "textarea", "select"):
            continue
        name = (e["text"] or e["aria"] or e["label"]).strip()
        if not name and not e["href"]:
            continue
        blob = (name + " " + e["href"]).lower()
        if any(w in blob for w in FORBIDDEN):
            continue
        href = e["href"]
        if href:
            hp = urllib.parse.urlparse(href).path.rstrip("/")
            if hp == cur_path.rstrip("/"):
                continue
        if href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        if href.startswith("http") and urllib.parse.urlparse(href).netloc != host:
            continue
        if (name.lower(), href) in visited:
            continue
        out.append({**e, "score": score(e), "name": name})
    out.sort(key=lambda x: -x["score"])
    return out[:10]


def llm_pick(cands, title, text):
    listing = "\n".join(f"{c['id']}: [{c['tag']}] {c['name']} -> {c['href']}" for c in cands)
    sysmsg = ("You control a web browser on an authorised test e-commerce site. The goal is to reach a way to "
              "message the seller: a chat button, a 'contact seller' link or an enquiry form. From the numbered "
              "elements choose the ONE best element to click next. Prefer 'item details', 'contact seller', 'chat' "
              "or 'enquiry'. Never choose the shop logo, the home link, category filters or login, cart, buy or "
              "payment elements. Reply JSON only: "
              '{"id": number, "reason": "short text"}')
    user = f"Page title: {title}\nVisible text: {text[:600]}\nElements:\n{listing}"
    try:
        r = requests.post(OLLAMA_URL, json={
            "model": NAV_MODEL, "stream": False, "format": "json", "keep_alive": "60m",
            "options": {"num_predict": 80, "num_ctx": 2048, "temperature": 0},
            "messages": [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}]}, timeout=300)
        data = json.loads(r.json()["message"]["content"])
        cid = int(re.sub(r"\D", "", str(data.get("id"))))
        for c in cands:
            if c["id"] == cid:
                return c, str(data.get("reason", ""))[:120]
    except Exception as e:
        print("llm_pick failed:", e, flush=True)
    return None, ""


def find_composer(els):
    best = None
    for e in els:
        if e["tag"] == "textarea":
            sc = 10
        elif e["tag"] == "input" and e["type"] in ("", "text", "search"):
            t = " ".join([e["placeholder"], e["aria"], e["name"], e["eid"], e["label"]]).lower()
            if "search" in t:
                continue
            sc = 8 if any(k in t for k in ("message", "chat", "enquir", "inquir", "query", "type", "comment",
                                            "question")) else 0
        else:
            continue
        if sc and (best is None or sc > best[0]):
            best = (sc, e)
    return best[1] if best else None


def body_lines(page):
    for _ in range(3):
        try:
            return [l.strip() for l in page.inner_text("body").splitlines() if l.strip()]
        except Exception:
            page.wait_for_timeout(500)
    return []


def get_run(run_id):
    with db() as c:
        r = c.execute("SELECT * FROM web_runs WHERE id=?", (run_id,)).fetchone()
    return dict(r) if r else None


def is_active(run_id, conv_id):
    with db() as c:
        r = c.execute("SELECT status FROM web_runs WHERE id=?", (run_id,)).fetchone()
        cv = c.execute("SELECT status FROM conversations WHERE id=?", (conv_id,)).fetchone()
    return bool(r and r["status"] == "running" and cv and cv["status"] == "active")


def over_limit(conv_id):
    with db() as c:
        conv = c.execute("SELECT case_ref FROM conversations WHERE id=?", (conv_id,)).fetchone()
        case = c.execute("SELECT max_ai_messages FROM cases WHERE case_ref=?", (conv["case_ref"],)).fetchone()
        n = c.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id=? AND direction='out' "
                      "AND sender='ai'", (conv_id,)).fetchone()["n"]
    return bool(case and n >= case["max_ai_messages"])


def finish(run_id, conv_id, status, detail):
    conv_status = {"completed": "completed", "paused": "paused", "stopped": None}.get(status, "failed")
    with db() as c:
        c.execute("UPDATE web_runs SET status=?, detail=?, finished_at=? WHERE id=? AND status='running'",
                  (status, detail[:300], now(), run_id))
        if conv_status:
            c.execute("UPDATE conversations SET status=? WHERE id=?", (conv_status, conv_id))
    audit("system", f"web_engagement_{status}", f"run {run_id}: {detail[:200]}")
    try:
        check_conversation(conv_id)
    except Exception:
        pass
    print(f"FINISHED {status}: {detail}", flush=True)


def shot(page, run_id, conv_id, action, detail):
    STEP[0] += 1
    folder = EVIDENCE / f"run_{run_id}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"step_{STEP[0]:02d}.png"
    try:
        page.screenshot(path=str(path))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        saved = str(path)
    except Exception:
        saved, digest = "", ""
    with db() as c:
        c.execute("INSERT INTO web_interactions (run_id, conversation_id, step, ts, page_url, action, detail, "
                  "screenshot, sha256) VALUES (?,?,?,?,?,?,?,?,?)",
                  (run_id, conv_id, STEP[0], now(), page.url, action, detail[:300], saved, digest))


def safe_click(page, selector):
    url_before = page.url
    try:
        page.click(selector, timeout=6000)
        return
    except Exception as e1:
        print("click problem:", str(e1)[:200], flush=True)
    # The click may have worked and started a page change that made Playwright time out
    page.wait_for_timeout(1500)
    try:
        gone = page.locator(selector).count() == 0
    except Exception:
        gone = True
    if page.url != url_before or gone:
        print("page changed after the click, treating it as success", flush=True)
        return
    try:
        page.click(selector, timeout=6000, force=True)
        return
    except Exception as e2:
        print("force click problem:", str(e2)[:200], flush=True)
    clicked = page.evaluate(
        "s => { const e = document.querySelector(s); if (e) { e.click(); return true; } return false; }",
        selector)
    if not clicked:
        print("element no longer on the page, continuing", flush=True)


def save_message(conv_id, direction, text, sender, run_id, turn):
    with db() as c:
        cur = c.execute("INSERT INTO messages (conversation_id, direction, platform_msg_id, text, ts, sender) "
                        "VALUES (?,?,?,?,?,?)", (conv_id, direction, f"web-{run_id}-{turn}-{direction}", text,
                                                 now(), sender))
        msg_id = cur.lastrowid
        if direction == "in":
            for kind, value in extract(text):
                c.execute("INSERT INTO identifiers (conversation_id, message_id, type, value, classification) "
                          "VALUES (?,?,?,?,?)", (conv_id, msg_id, kind, value, "Directly observed identifier"))
    audit("ai" if direction == "out" else "system", "web_message_" + ("sent" if direction == "out" else "received"),
          f"conversation {conv_id}: {text[:100]}")
    return msg_id
FALLBACKS = [
    "Can you please share your contact number and website so I can check your shop?",
    "How should I make the payment? Is there a UPI ID or bank account I can use?",
    "Can you tell me your shop name and where you are located?",
    "Is there any refund or warranty if I pay the advance?",
]


def compose(conv_id, turn):
    with db() as c:
        hist = c.execute("SELECT direction, text FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 8",
                         (conv_id,)).fetchall()[::-1]
        ids = c.execute("SELECT type, value FROM identifiers WHERE conversation_id=?", (conv_id,)).fetchall()
    known = "; ".join(f"{r['type']}={r['value']}" for r in ids) or "none yet"
    msgs = [{"role": "system", "content": PERSONA.format(known=known) +
             "\nYou are messaging a seller through their shop website. Write only your next message to the seller."}]
    for h in hist:
        msgs.append({"role": "assistant" if h["direction"] == "out" else "user", "content": h["text"]})
    for attempt in range(2):
        try:
            r = requests.post(OLLAMA_URL, json={
                "model": CHAT_MODEL, "stream": False, "keep_alive": "60m",
                "options": {"num_predict": 70, "num_ctx": 1024, "temperature": 0.7}, "messages": msgs}, timeout=300)
            data = r.json()
            text = (data.get("message", {}).get("content") or "").strip().strip('"')
            text = " ".join(text.split())[:250]
            if text:
                return text
            print("compose: empty reply from the model", data.get("error", ""), flush=True)
        except Exception as e:
            print("compose failed:", e, flush=True)
    audit("system", "ai_fallback_message",
          f"conversation {conv_id}: the model gave no usable message, a standard follow-up was used")
    return FALLBACKS[(turn - 1) % len(FALLBACKS)]


def wait_for_reply(page, seen, sent_text):
    s = sent_text.lower()[:40]
    lines, new = [], []
    for _ in range(16):
        page.wait_for_timeout(500)
        lines = body_lines(page)
        try:
            els = page.evaluate(OBSERVE_JS)
        except Exception:
            continue
        labels = {x["text"] for x in els} | {x["aria"] for x in els}
        new = [l for l in lines if l not in seen and s not in l.lower() and l not in labels]
        if new:
            return lines, new
    return lines, new


def main(run_id):
    from playwright.sync_api import sync_playwright

    run = get_run(run_id)
    if not run:
        print("run not found")
        return
    base = urllib.parse.urlparse(run["url"])
    host = base.netloc
    case_ref = run["case_ref"] or get_setting("active_case", "UNASSIGNED")
    with db() as c:
        conv = c.execute("SELECT id FROM conversations WHERE platform='E-commerce' AND chat_id=?",
                         (run["url"],)).fetchone()
        if conv:
            conv_id = conv["id"]
            c.execute("UPDATE conversations SET status='active', case_ref=? WHERE id=?", (case_ref, conv_id))
        else:
            cur = c.execute("INSERT INTO conversations (platform, chat_id, username, case_ref, status, created_at) "
                            "VALUES (?,?,?,?,?,?)", ("E-commerce", run["url"], host, case_ref, "active", now()))
            conv_id = cur.lastrowid
        c.execute("UPDATE web_runs SET conversation_id=? WHERE id=?", (conv_id, run_id))
    audit("system", "web_engagement_started", f"run {run_id}: {run['url']} (conversation {conv_id})")

    turns, sent, steps = run["turns"], 0, 0
    max_steps = turns * 6 + 8
    visited, seen, last_title = set(), set(), ""

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=HEADLESS, slow_mo=250, args=[
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--disable-background-timer-throttling"])
            page = browser.new_context(viewport={"width": 1200, "height": 800}).new_page()
            page.set_default_timeout(15000)
            page.goto(run["url"])
            page.bring_to_front()
            shot(page, run_id, conv_id, "open_page", run["url"])

            while sent < turns and steps < max_steps:
                steps += 1
                if not is_active(run_id, conv_id):
                    finish(run_id, conv_id, "stopped", "Stopped by the investigator")
                    break
                if urllib.parse.urlparse(page.url).netloc != host:
                    finish(run_id, conv_id, "restricted", f"Page left the approved domain ({page.url})")
                    break
                page.wait_for_timeout(600)
                html = page.content().lower()
                hit = next((w for w in BLOCK_WORDS if w in html), None)
                if hit:
                    shot(page, run_id, conv_id, "blocked", "CAPTCHA or bot check detected")
                    finish(run_id, conv_id, "restricted",
                           "CAPTCHA or bot check detected. Stopped without attempting to bypass it.")
                    break
                els = page.evaluate(OBSERVE_JS)
                lines = body_lines(page)
                seen.update(lines)
                composer = find_composer(els)

                if composer:
                    if over_limit(conv_id):
                        audit("system", "scope_limit_reached",
                              f"conversation {conv_id}: AI paused, fresh investigator authorisation needed")
                        finish(run_id, conv_id, "paused", "Case message limit reached. Fresh authorisation needed.")
                        break
                    if sent == 0:
                        text = (f"Hi, I am interested in the {last_title}. Is it still available, and what is the price?"
                                if last_title and len(last_title) < 60 else
                                "Hi, I saw your listing. Is it still available, and what is the price?")
                    else:
                        text = compose(conv_id, sent)
                    if not text:
                        finish(run_id, conv_id, "failed", "The local AI model produced no message")
                        break
                    for e in els:  # fill other visible fields with fictitious persona details
                        if e["id"] == composer["id"] or e["tag"] != "input":
                            continue
                        t = " ".join([e["label"], e["placeholder"], e["name"], e["aria"]]).lower()
                        value = PERSONA_EMAIL if (e["type"] == "email" or "email" in t) else \
                            PERSONA_NAME if ("name" in t and e["type"] in ("", "text")) else None
                        if value:
                            page.locator(f'[data-hg-id="{e["id"]}"]').fill(value)
                    box = page.locator(f'[data-hg-id="{composer["id"]}"]')
                    box.focus()
                    box.press_sequentially(text, delay=20)
                    shot(page, run_id, conv_id, "type_message", text)
                    btn = page.evaluate(SEND_JS, str(composer["id"]))
                    if btn:
                        safe_click(page, f'[data-hg-id="{btn}"]')
                    else:
                        page.keyboard.press("Enter")
                    try:
                        page.wait_for_load_state("domcontentloaded", timeout=4000)
                    except Exception:
                        pass
                    sent += 1
                    save_message(conv_id, "out", text, "ai", run_id, sent)
                    after, new = wait_for_reply(page, seen, text)
                    seen.update(after)
                    reply = " ".join(new)[:800]
                    shot(page, run_id, conv_id, "read_reply", reply[:200] or "no new text detected")
                    if reply:
                        save_message(conv_id, "in", reply, urllib.parse.urlparse(page.url).netloc, run_id, sent)
                    visited.clear()
                    page.wait_for_timeout(1500)
                    continue

                last_title = page.title().strip()
                if any(e["type"] == "password" for e in els):
                    shot(page, run_id, conv_id, "blocked", "Login required")
                    finish(run_id, conv_id, "restricted",
                           "Login required (unsupported authentication). Stopped without attempting to log in.")
                    break
                cands = candidates(els, host, visited, urllib.parse.urlparse(page.url).path)
                if not cands:
                    shot(page, run_id, conv_id, "blocked", "No communication interface found")
                    finish(run_id, conv_id, "restricted", "No chat, enquiry form or seller contact option was found.")
                    break
                pick, why = llm_pick(cands, last_title, " ".join(lines))
                how = "AI choice"
                top = cands[0]
                if pick is None:
                    pick, how = top, "keyword fallback"
                elif pick["score"] + 2 < top["score"]:
                    pick, how = top, "keyword override (AI choice scored low)"
                visited.add((pick["name"].lower(), pick["href"]))
                safe_click(page, f'[data-hg-id="{pick["id"]}"]')
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=5000)
                except Exception:
                    pass
                page.wait_for_timeout(800)
                shot(page, run_id, conv_id, "click", f"{pick['name']} ({how}) {why}")
            else:
                if sent >= turns:
                    finish(run_id, conv_id, "completed", f"Sent {sent} message(s) and recorded the replies.")
                else:
                    finish(run_id, conv_id, "restricted", "Step limit reached before the engagement completed.")
            browser.close()
    except Exception as e:
        traceback.print_exc()
        finish(run_id, conv_id, "failed", f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main(int(sys.argv[1]))