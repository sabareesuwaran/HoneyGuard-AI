from voice import mic_widget, speak

from visuals import aegis_background
import streamlit as st
import requests
import time
from pathlib import Path
ASSETS = Path(__file__).parent / "assets"

st.set_page_config(
    page_title="HoneyGuard AI",
    page_icon=str(ASSETS / "aegis_favicon.png"),
    layout="wide"
)
def send_manual(cid, username):
    text = (st.session_state.get(f"tx{cid}") or "").strip()
    if not text:
        return
    try:
        r = requests.post(f"{API_URL}/conversations/{cid}/send", json={"text": text}, timeout=30)
        ok = r.status_code == 200 and r.json().get("sent")
    except (requests.RequestException, ValueError):
        ok = False
    st.session_state[f"tx{cid}"] = ""
    st.session_state["note_n"] = st.session_state.get("note_n", 0) + 1
    st.session_state["voice_note"] = (f"Sent to {username}. The AI stays paused until you resume it." if ok
                                      else "The message could not be delivered. Check the audit log.")
API_URL = "http://127.0.0.1:8000"
st.markdown("""
<style>
html, body { background: radial-gradient(circle at 50% 40%, #0b1a2e 0%, #05080f 70%) fixed !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] { background: transparent !important; }
[data-testid="stHeader"] { background: transparent !important; }
[data-testid="stBottom"], [data-testid="stBottom"] > div { background: transparent !important; }

/* Text */
.stApp p, .stApp span, .stApp label, .stApp li, .stApp div, .stApp td, .stApp th { color: #cfe8ff; }
h1, h2, h3 { color: #4fd8ff !important; letter-spacing: 1.5px; text-shadow: 0 0 12px #4fd8ff55; }

/* Chat input: dark box, light text */
[data-testid="stChatInput"] { border: 1px solid #4fd8ff !important; border-radius: 12px; box-shadow: 0 0 14px #4fd8ff33; background: #0a1220 !important; }
[data-testid="stChatInput"] > div, [data-testid="stChatInput"] div { background: #0a1220 !important; }
[data-testid="stChatInput"] textarea { color: #e6f6ff !important; -webkit-text-fill-color: #e6f6ff !important; caret-color: #4fd8ff; background: transparent !important; }
[data-testid="stChatInput"] textarea::placeholder { color: #7fa6c4 !important; -webkit-text-fill-color: #7fa6c4 !important; }

/* Other inputs, messages, alerts, buttons */
.stTextInput input, .stTextArea textarea { background: #0a1220 !important; color: #e6f6ff !important; border: 1px solid #12324a !important; }
[data-testid="stChatMessage"] { border: 1px solid #12324a; border-radius: 12px; background: rgba(10,18,32,.8); }
[data-testid="stAlert"] { background: rgba(10,26,46,.85) !important; border: 1px solid #12324a; }
[data-testid="stAlert"] * { color: #cfe8ff !important; }
[data-testid="stSidebar"] { background: rgba(7,13,24,.92) !important; border-right: 1px solid #12324a; }
.stButton > button { background: #0a1a2e; color: #4fd8ff; border: 1px solid #4fd8ff; border-radius: 8px; }
.stButton > button:hover { background: #4fd8ff; color: #05080f; box-shadow: 0 0 14px #4fd8ff; }
[data-testid="stVerticalBlockBorderWrapper"] { border-color: #12324a !important; }
.orb { display:inline-block; width:14px; height:14px; border-radius:50%; margin-right:10px;
       background:#4fd8ff; box-shadow:0 0 14px #4fd8ff; animation:pulse 2s infinite; vertical-align:middle; }
@keyframes pulse { 0%{box-shadow:0 0 4px #4fd8ff;} 50%{box-shadow:0 0 22px #4fd8ff;} 100%{box-shadow:0 0 4px #4fd8ff;} }
[data-testid="stAlertContainer"], [data-testid="stNotification"], div[role="alert"] { background: rgba(10,26,46,.85) !important; border: 1px solid #4fd8ff55 !important; border-radius: 10px; }
div[role="alert"] * { color: #bfe9ff !important; }
hr { border-color: #12324a !important; opacity: .6; }.block-container { padding-bottom: 8rem !important; }
[data-baseweb="select"] > div { background: #0a1220 !important; border: 1px solid #12324a !important; }
[data-baseweb="select"] *, [data-baseweb="popover"] * { color: #e6f6ff !important; }
[data-baseweb="popover"] ul { background: #0a1220 !important; }
[data-testid="stChatInput"] { border: 1px solid #3dffa0 !important; box-shadow: 0 0 22px rgba(61,255,160,.30), 0 0 60px rgba(79,216,255,.12) !important; }
</style>
""", unsafe_allow_html=True)
if "messages" not in st.session_state:
    st.session_state.messages = []

if "page" not in st.session_state:
    st.session_state.page = "AI Command Centre"

with st.sidebar:
    st.markdown("AEGIS ONLINE")
    st.toggle("🔊 Spoken replies", value=True, key="voice_replies")
    mic_widget()

col_logo, col_title = st.columns([1, 9])
with col_logo:
    st.image(str(ASSETS / "aegis_icon.png"), width=90)
with col_title:
    st.markdown("<h1 style='margin:0;padding-top:6px;'>HONEYGUARD AI</h1>"
                "<div style='color:#7fa6c4;letter-spacing:3px;font-size:13px;'>"
                "CYBERCRIME INVESTIGATION INTELLIGENCE PLATFORM</div>",
                unsafe_allow_html=True)
# Backend status
try:
    response = requests.get(
        f"{API_URL}/health",
        timeout=3
    )
    if response.status_code == 200:
        st.success("SYSTEM ONLINE · Backend connected")
    else:
        st.warning("Backend response error")
except requests.RequestException:
    st.error("SYSTEM OFFLINE · Backend unreachable")

st.divider()

# Command processor
def process_command(command):
    try:
        r = requests.post(f"{API_URL}/command", json={"text": command}, timeout=120)
        data = r.json()
    except requests.RequestException:
        return "Backend is not reachable."
    if data.get("page"):
        st.session_state.page = data["page"]
    if data.get("action"):
        st.session_state.pending = data["action"]
    if "focus" in data:
        st.session_state.focus_cid = data["focus"]
    return data["reply"]

# Main assistant
st.header("AI Command Centre")

st.write(
    "Hello! I am HoneyGuard AI. "
    "How can I assist with your investigation?"
)

for message in st.session_state.messages:

    with st.chat_message(message["role"]):
        st.write(message["content"])
if "pending" in st.session_state:
    a = st.session_state.pending
    with st.container(border=True):
        st.warning(f"Action awaiting approval: {a['action']}")
        st.write(f"**Target:** {a['target']}  |  **Objective:** {a['objective']}")
        c1, c2 = st.columns(2)
        if c1.button("✅ Approve", key="approve"):
            requests.post(f"{API_URL}/actions/{a['id']}/approve")
            st.session_state.messages.append(
                {"role": "assistant", "content": f"Approved: {a['action']}. Execution will be added next."})
            del st.session_state.pending
            st.rerun()
        if c2.button("❌ Reject", key="reject"):
            requests.post(f"{API_URL}/actions/{a['id']}/reject")
            st.session_state.messages.append(
                {"role": "assistant", "content": "Action rejected."})
            del st.session_state.pending
            st.rerun()
command = st.chat_input(
    "Give HoneyGuard AI a command..."
)

if command:

    st.session_state.messages.append({
        "role": "user",
        "content": command
    })

    try:
        st.session_state.conversations = requests.get(
            f"{API_URL}/conversations", timeout=3
        ).json()
    except requests.RequestException:
        pass

    quick = local_answer(command)
    if quick is not None:
        st.session_state.messages.append({"role": "assistant", "content": quick})
  
    else:
          st.session_state.messages.append({"role": "assistant", "content": reply})
          st.rerun()
    st.session_state.messages.append({
        "role": "assistant",
        "content": reply
    })

    st.rerun()

# Current module
st.divider()

st.subheader(
    "Current Module: " + st.session_state.page
)

if st.session_state.page == "URL Intelligence":
    url = st.text_input("Enter suspicious website URL")

elif st.session_state.page == "Message Intelligence":
    message = st.text_area("Enter suspicious message")

elif st.session_state.page == "Dashboard":
    st.info("Investigation dashboard workspace")

elif st.session_state.page == "Investigations":
    st.info("Investigation management workspace")

elif st.session_state.page == "Evidence Reports":
    st.caption("Exports contain original messages, extracted indicators and an evidence-linked report. "
               "Every file is hashed with SHA-256.")
    refs = requests.get(f"{API_URL}/reports/cases").json()
    if not refs:
        st.info("No cases or conversations yet.")
    else:
        ref = st.selectbox("Case", refs)
        if st.button("📄 Generate evidence package and report"):
            with st.spinner("Building files and computing hashes..."):
                rr = requests.post(f"{API_URL}/reports/generate", params={"case_ref": ref}, timeout=180)
            if rr.status_code == 200:
                st.success("Export complete.")
            else:
                try:
                    msg = rr.json().get("detail", "Export failed")
                except ValueError:
                    msg = f"Server error {rr.status_code}: {rr.text[:200]}"
                st.error(msg)
        for e in requests.get(f"{API_URL}/reports/exports", params={"case_ref": ref}).json():
            with st.container(border=True):
                st.write(f"**{e['kind']}** · {e['filename']} · exported {e['exported_at']}")
                st.code(e["sha256"], language=None)
                d1, d2 = st.columns(2)
                data = requests.get(f"{API_URL}/reports/download/{e['id']}").content
                d1.download_button(f"⬇ Download {e['kind']}", data=data, file_name=e["filename"], key=f"dl{e['id']}")
                if d2.button("🔍 Verify integrity", key=f"vf{e['id']}"):
                    v = requests.get(f"{API_URL}/reports/verify/{e['id']}").json()
                    if v["match"]:
                        st.success("Hash matches. The file is unchanged since export.")
                    else:
                        st.error("HASH MISMATCH. The file has been modified since export.")
elif st.session_state.page == "Platforms":
    for i in requests.get(f"{API_URL}/integrations").json():
        icon = {"Connected": "🟢", "Error": "🔴"}.get(i["status"], "🟡")
        st.write(f"{icon} **{i['platform']}**: {i['status']} ({i['detail']})")

elif st.session_state.page == "Conversations":
    if st.button("🔄 Refresh"):
        st.rerun()
    for s in requests.get(f"{API_URL}/case-suggestions").json():
        with st.container(border=True):
            st.warning(f"🔗 Possible case match: conversation #{s['conversation_id']} "
                       f"(@{s['username']}, {s['platform']}) ↔ case {s['case_ref']}")
            st.write(s["reason"])
            st.caption(f"Currently linked to: {s['current_case']}. This is a lead based on an exact match, "
                       "not proof. Nothing is linked until you accept.")
            b1, b2 = st.columns(2)
            if b1.button("✅ Link to this case", key=f"sa{s['id']}"):
                requests.post(f"{API_URL}/case-suggestions/{s['id']}/decide", json={"decision": "Accepted"})
                st.rerun()
            if b2.button("❌ Not related", key=f"sr{s['id']}"):
                requests.post(f"{API_URL}/case-suggestions/{s['id']}/decide", json={"decision": "Rejected"})
                st.rerun()
    convs = requests.get(f"{API_URL}/conversations").json()
    focus = st.session_state.get("focus_cid")
    if focus:
        convs = [cv for cv in convs if cv["id"] == focus]
        st.caption(f"Showing conversation #{focus} only.")
        if st.button("Show all conversations", key="showall"):
            st.session_state.focus_cid = None
            st.rerun()
    if not convs:
        st.info("No conversations yet. Message your Telegram bot from a test account.")
    case_refs = [c["case_ref"] for c in requests.get(f"{API_URL}/cases").json()["cases"]]
    for cv in convs:
        cid = cv["id"]
        with st.container(border=True):
            st.write(f"**#{cid} · {cv['platform']} · @{cv['username']}** · status: `{cv['status']}` · case {cv['case_ref']}")
            opts = ["(not linked)"] + case_refs
            cur = cv["case_ref"] if cv["case_ref"] in case_refs else "(not linked)"
            sel = st.selectbox("Linked case", opts, index=opts.index(cur), key=f"cs{cid}")
            if sel != cur and sel != "(not linked)":
                requests.post(f"{API_URL}/conversations/{cid}/assign", json={"case_ref": sel})
                st.rerun()
            detail = requests.get(f"{API_URL}/conversations/{cid}").json()
            for m in detail["messages"]:
                who = "🧑 contact" if m["direction"] == "in" else f"🤖 {m['sender']}"
                st.caption(f"{m['ts']} · {who}")
                st.write(m["text"])
            if detail["identifiers"]:
                st.write("**Extracted identifiers**")
                st.table([{"type": i["type"], "value": i["value"], "class": i["classification"],
                           "source msg": i["message_id"]} for i in detail["identifiers"]])
            cols = st.columns(4)
            if cv["status"] == "pending_approval" and cols[0].button("✅ Approve engagement", key=f"ap{cid}"):
                requests.post(f"{API_URL}/conversations/{cid}/approve"); st.rerun()
            if cv["status"] == "active" and cols[1].button("⏸ Pause", key=f"pa{cid}"):
                requests.post(f"{API_URL}/conversations/{cid}/pause"); st.rerun()
            if cv["status"] == "paused" and cols[2].button("▶ Resume AI", key=f"re{cid}"):
                requests.post(f"{API_URL}/conversations/{cid}/resume"); st.rerun()
            if cv["status"] != "completed" and cols[3].button("⏹ Stop", key=f"st{cid}"):
                requests.post(f"{API_URL}/conversations/{cid}/stop"); st.rerun()
            st.text_input(f"Manual reply to #{cid} (pauses the AI)", key=f"tx{cid}")
            st.button("Send as investigator", key=f"sd{cid}", on_click=send_manual, args=(cid, cv["username"]))
elif st.session_state.page == "Cases":
    data = requests.get(f"{API_URL}/cases").json()
    st.write(f"**Active case:** {data['active'] or 'none'}")
    with st.form("new_case"):
        ref = st.text_input("Case / complaint reference *", placeholder="TN-102")
        category = st.selectbox("Suspected cybercrime category", [
            "Online investment / trading fraud", "Fake employment scam", "Task-based scam",
            "Fraudulent e-commerce", "Customer-care impersonation", "Loan / financial-service fraud",
            "Other online financial fraud"])
        handle = st.text_input("Suspect handle / phone / username")
        url = st.text_input("Website URL (if any)")
        background = st.text_area("Background information")
        prior = st.text_input("Previous complaint or intelligence references")
        objective = st.text_input("Engagement objective",
                                  value="Identify contact, website and payment identifiers")
        platforms = st.multiselect("Permitted platforms", ["Telegram", "WhatsApp", "E-commerce"],
                                   default=["Telegram"])
        max_msgs = st.number_input("Maximum AI messages per conversation", 1, 200, 20)
        submitted = st.form_submit_button("Create case")
    if submitted:
        r = requests.post(f"{API_URL}/cases", json={
            "case_ref": ref, "category": category, "suspect_handle": handle, "suspect_url": url,
            "background": background, "prior_refs": prior, "objective": objective,
            "platforms": ", ".join(platforms), "max_ai_messages": int(max_msgs)})
        if r.status_code == 200:
            st.success(f"Case {ref} created.")
            st.rerun()
        else:
            st.error(r.json().get("detail", "Could not create case"))
    for cs in data["cases"]:
        with st.container(border=True):
            st.write(f"**{cs['case_ref']}** · {cs['category']} · limit {cs['max_ai_messages']} AI messages")
            st.caption(f"Scope: {cs['platforms']} · Objective: {cs['objective']}")
            if cs["case_ref"] != data["active"] and st.button("Make active", key=f"act{cs['id']}"):
                requests.post(f"{API_URL}/cases/{cs['case_ref']}/activate")
                st.rerun()
elif st.session_state.page == "Intelligence":
    st.caption("Shared indicators are investigative leads. They are not proof that two accounts belong to the same person.")
    matches = requests.get(f"{API_URL}/correlations").json()
    if not matches:
        st.info("No shared indicators across conversations yet.")
    for m in matches:
        with st.container(border=True):
            tag = "🔴 EXACT MATCH" if m["strength"] == "exact" else "🟡 WEAKER SIMILARITY"
            st.write(f"**{tag}** · {m['type']} · `{m['value']}`")
            for cv in m["conversations"]:
                st.write(f"• Conversation #{cv['id']} · {cv['platform']} · @{cv['username']} · "
                         f"case {cv['case_ref']} · `{cv['raw_value']}` · source message {cv['message_id']}")
            st.caption(f"Investigator verification: **{m['status']}**")
            c1, c2 = st.columns(2)
            if c1.button("✅ Accept link", key=f"ac{m['key']}"):
                requests.post(f"{API_URL}/correlations/decide", json={"key": m["key"], "decision": "Accepted"})
                st.rerun()
            if c2.button("❌ Reject link", key=f"rj{m['key']}"):
                requests.post(f"{API_URL}/correlations/decide", json={"key": m["key"], "decision": "Rejected"})
                st.rerun()
    with st.expander("🧪 Add simulated test conversation (development only, not a live platform)"):
        sim_user = st.text_input("Simulated account name", value="fake_shop_site")
        sim_text = st.text_area("Message from that account",
                                value="Our payment id is scammer@ybl, visit www.quick-profit.xyz")
        if st.button("Add simulated message"):
            requests.post(f"{API_URL}/dev/simulate", json={"username": sim_user, "text": sim_text})
            st.rerun()
elif st.session_state.page == "Profiles":
    convs = requests.get(f"{API_URL}/conversations").json()
    if not convs:
        st.info("No conversations yet.")
    else:
        labels = {f"#{c['id']} · {c['platform']} · @{c['username']} · case {c['case_ref']}": c["id"] for c in convs}
        cid = labels[st.selectbox("Account", list(labels))]
        if st.button("🧠 Run AI fraud analysis"):
            with st.spinner("Local AI is analysing the conversation (1-2 minutes on CPU)..."):
                rr = requests.post(f"{API_URL}/analysis/{cid}/run", timeout=600)
            if rr.status_code != 200:
                st.error(rr.json().get("detail", "Analysis failed"))
        p = requests.get(f"{API_URL}/profile/{cid}").json()
        cv, an, msgs = p["conversation"], p["analysis"], p["messages"]

        def ref_block(mid):
            m = msgs.get(str(mid))
            return f'message #{mid} ({m["ts"]}): "{m["text"][:200]}"' if m else f"message #{mid}"

        st.markdown("### Suspect account profile")
        st.caption("Investigative intelligence only. It does not identify an individual.")
        st.write(f"**Platform:** {cv['platform']} · **Account:** @{cv['username']} · "
                 f"**Chat ID:** {cv['chat_id']} · **Case:** {cv['case_ref']} · **Status:** {cv['status']}")

        if not an:
            st.info("No analysis yet. Click 'Run AI fraud analysis'.")
        else:
            f = an["findings"]
            with st.container(border=True):
                st.write(f"**Suggested fraud category (AI-generated inference):** {an['category']} "
                         f"· confidence: {an['confidence']}")
                st.write(an["summary"])
                st.caption(f"Method: {f['source']} · Investigator verification: **{an['status']}**")
                for r_ in f["reasons"]:
                    st.write(f"• {r_.get('why', '')} → {ref_block(r_['message_id'])}")
                if f["payment_requests"]:
                    st.write("**Payment requests**")
                    for r_ in f["payment_requests"]:
                        st.write(f"• {r_.get('what', '')} → {ref_block(r_['message_id'])}")
                if f["contradictions"]:
                    st.write("**Possible contradictions**")
                    for x in f["contradictions"]:
                        st.write(f"• {x['what']}")
                        for mid in x["message_ids"]:
                            st.caption(ref_block(mid))
                if f["questions"]:
                    st.write("**Unresolved questions**")
                    for q in f["questions"]:
                        st.write(f"• {q}")
                remarks = st.text_area("Investigator remarks", value=an.get("remarks") or "", key=f"rm{cid}")
                b1, b2 = st.columns(2)
                if b1.button("✅ Accept classification", key=f"aa{cid}"):
                    requests.post(f"{API_URL}/analysis/{cid}/verify",
                                  json={"decision": "Accepted", "remarks": remarks})
                    st.rerun()
                if b2.button("❌ Reject classification", key=f"ar{cid}"):
                    requests.post(f"{API_URL}/analysis/{cid}/verify",
                                  json={"decision": "Rejected", "remarks": remarks})
                    st.rerun()

        st.markdown("#### Identifiers and claims")
        if not p["identifiers"]:
            st.caption("None recorded yet.")
        for i in p["identifiers"]:
            c1, c2, c3, c4, c5 = st.columns([2, 4, 4, 1, 1])
            c1.write(i["type"])
            c2.code(i["value"])
            c3.caption(f'{i["classification"]} · source msg #{i["message_id"]} · {i["verification"]}')
            if c4.button("✅", key=f"ia{i['id']}"):
                requests.post(f"{API_URL}/identifiers/{i['id']}/verify", json={"decision": "Accepted"})
                st.rerun()
            if c5.button("❌", key=f"ir{i['id']}"):
                requests.post(f"{API_URL}/identifiers/{i['id']}/verify", json={"decision": "Rejected"})
                st.rerun()

        st.markdown("#### Cross-platform and cross-case exact matches")
        if not p["matches"]:
            st.caption("No exact matches with other conversations.")
        for m in p["matches"]:
            st.write(f"🔴 `{m['value']}` ({m['type']}) also appears in conversation #{m['other_conversation']} "
                     f"· {m['other_platform']} · @{m['other_account']} · case {m['other_case']}")
        st.caption("A shared indicator is a lead, not proof that two accounts belong to the same person.")

elif st.session_state.page == "Web Engagements":
    st.caption("The agent opens an approved website in a visible browser, finds the seller's chat or enquiry "
               "interface by itself, and talks to the seller. It stays on the approved domain and stops at any "
               "CAPTCHA, login or unsupported action.")
    with st.form("web_req"):
        url = st.text_input("Approved website URL", value="http://127.0.0.1:9000/shop1")
        objective = st.text_input("Engagement objective", value="Find seller contact, website and payment details")
        turns = st.slider("Messages to send", 1, 6, 3)
        sub = st.form_submit_button("Request engagement")
    if sub:
        rr = requests.post(f"{API_URL}/webagent/request",
                           json={"url": url, "objective": objective, "turns": turns})
        if rr.status_code == 200:
            st.rerun()
        else:
            st.error(rr.json().get("detail", "Request failed"))
    if st.button("🔄 Refresh"):
        st.rerun()
    runs = requests.get(f"{API_URL}/webagent/runs").json()
    for r in runs:
        with st.container(border=True):
            st.write(f"**Run #{r['id']}** · {r['url']} · case {r['case_ref']} · status `{r['status']}`")
            if r["detail"]:
                st.caption(r["detail"])
            if r["status"] == "pending_approval":
                st.warning(f"Awaiting approval. The agent will stay on {r['url'].split('/')[2]}, will not log in, "
                           f"solve CAPTCHAs or make payments, and will send at most {r['turns']} messages.")
                b1, b2 = st.columns(2)
                if b1.button("✅ Approve engagement", key=f"wa{r['id']}"):
                    requests.post(f"{API_URL}/webagent/{r['id']}/approve")
                    st.rerun()
                if b2.button("❌ Reject", key=f"wr{r['id']}"):
                    requests.post(f"{API_URL}/webagent/{r['id']}/reject")
                    st.rerun()
            if r["status"] == "running" and st.button("⏹ Stop", key=f"ws{r['id']}"):
                requests.post(f"{API_URL}/webagent/{r['id']}/stop")
                st.rerun()
            if r["conversation_id"]:
                st.caption(f"Recorded as conversation #{r['conversation_id']} (see Conversations).")
            steps = requests.get(f"{API_URL}/webagent/{r['id']}/steps").json()
            if steps:
                with st.expander(f"Recorded interactions ({len(steps)})"):
                    show = st.checkbox("Show screenshots", key=f"sh{r['id']}")
                    for s_ in steps:
                        st.write(f"**Step {s_['step']}** · {s_['action']} · {s_['detail']}")
                        st.caption(f"{s_['page_url']} · {s_['ts']} · SHA-256 {s_['sha256'][:16]}...")
                        if show:
                            img = requests.get(f"{API_URL}/webagent/shot/{s_['id']}")
                            if img.status_code == 200:
                                st.image(img.content, width=500)
    if any(r["status"] == "running" for r in runs):
        time.sleep(3)
        st.rerun()

if "spoken_upto" not in st.session_state:
    st.session_state.spoken_upto = len(st.session_state.messages)
if st.session_state.voice_replies and len(st.session_state.messages) > st.session_state.spoken_upto:
    last = st.session_state.messages[-1]
    st.session_state.spoken_upto = len(st.session_state.messages)
    if last["role"] == "assistant":
        speak(last["content"], len(st.session_state.messages))

aegis_background()

note = st.session_state.pop("voice_note", None)
if note:
    st.toast(note)
    speak(note, 100000 + st.session_state.get("note_n", 0))

