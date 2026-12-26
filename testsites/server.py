import html
import urllib.parse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel

app = FastAPI(title="HoneyGuard test shops")
CHAT1, ENQ2 = [], []
NOTE = "<p style='color:#888;font-size:12px;margin:30px 20px'>Hackathon test website. Simulated shop, no real products or payments.</p>"

P1 = {1: ("Smart Watch X1", "Rs 1499"), 2: ("Wireless Earbuds Pro", "Rs 999"), 3: ("Power Bank 20000mAh", "Rs 1199")}
P2 = {1: ("Bluetooth Speaker Mini", "Rs 2499"), 2: ("Gaming Mouse RGB", "Rs 1299"), 3: ("4K Action Camera", "Rs 2999")}

CSS1 = """
body{font-family:Arial;margin:0;background:#fff7ed;color:#222}
header{background:#c2410c;color:#fff;padding:14px 20px;font-size:22px;font-weight:bold}
.grid{display:flex;gap:16px;padding:20px;flex-wrap:wrap}
.card{background:#fff;border:1px solid #fed7aa;border-radius:8px;padding:16px;width:220px}
a{color:#c2410c}
.wrap{padding:20px;max-width:700px}
#chat-toggle{position:fixed;bottom:20px;right:20px;background:#c2410c;color:#fff;border:0;border-radius:24px;padding:12px 18px;cursor:pointer}
#chat-box{position:fixed;bottom:70px;right:20px;width:310px;background:#fff;border:1px solid #c2410c;border-radius:8px;padding:10px}
#chat-log{height:220px;overflow:auto;font-size:14px;margin-bottom:8px}
.seller{background:#ffedd5;margin:4px 0;padding:6px;border-radius:6px}
.me{background:#e5e7eb;margin:4px 0;padding:6px;border-radius:6px}
#chat-input{width:68%}
"""

CSS2 = """
body{font-family:Georgia,serif;margin:0;background:#f1f5f9;color:#0f172a}
nav{background:#0f172a;padding:12px 20px}
nav a{color:#e2e8f0;margin-right:18px;text-decoration:none}
.layout{display:flex}
aside{width:180px;background:#e2e8f0;padding:16px;min-height:420px}
aside a{display:block;margin:8px 0;color:#0f172a}
main{padding:20px;flex:1}
.item{background:#fff;border-left:4px solid #0ea5e9;padding:12px;margin:10px 0}
label{display:block;margin:10px 0}
input,textarea{display:block;width:320px;padding:6px}
button{background:#0ea5e9;color:#fff;border:0;padding:8px 16px;cursor:pointer}
.thread{background:#fff;padding:12px;margin:10px 0;border:1px solid #cbd5e1}
"""


def page(title, css, body):
    return HTMLResponse(
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{title}</title><style>{css}</style></head><body>{body}{NOTE}</body></html>")


def seller_reply(text, turn):
    t = text.lower()
    if "price" in t or "how much" in t or "cost" in t:
        if turn < 4:
            return "Price is Rs 1499 only today. Limited stock! Pay Rs 500 advance on UPI trendydeals@ybl to book. WhatsApp 9876543210 for fast booking."
        return "Sorry, offer changed. Price is now Rs 1999 and advance is Rs 800. UPI trendydeals@ybl"
    if "cod" in t or "cash on delivery" in t:
        return "COD not available for this offer. Advance payment is compulsory."
    if "website" in t or "site" in t or "link" in t:
        return "Our offers site is www.trendydeals-offers.xyz. Faster booking on WhatsApp 9876543210."
    if "whatsapp" in t or "call" in t or "number" in t or "contact" in t:
        return "WhatsApp or call 9876543210 for a special discount."
    if "who" in t or "name" in t or "where" in t or "located" in t:
        return "I am Rahul from Trendy Deals, Chennai. We ship all over India."
    if "refund" in t or "return" in t or "guarantee" in t:
        return "100 percent genuine product, but no refund on advance payment."
    return ["Hello! Which product are you interested in?",
            "Stock is almost finished, please book now.",
            "Many customers are waiting, pay the advance to reserve yours."][turn % 3]


def seller_reply2(text, turn):
    t = text.lower()
    pay = ("Transfer the advance to A/C 123456789012, IFSC HDFC0001234, name Gadget Zone Traders. "
           "Send the screenshot to gadgetzone.sales@gmail.com. For help call 9876543210.")
    if "pay" in t or "payment" in t or "account" in t or "upi" in t:
        return pay
    if "price" in t or "cost" in t or "how much" in t:
        base = "Dear customer, the Gadget Zone price is Rs 2499 with free delivery. Please pay a Rs 1000 booking advance."
        return base + (" " + pay if turn >= 1 else "")
    if "warranty" in t or "guarantee" in t or "genuine" in t or "refund" in t:
        return "All items carry a 2 year warranty. Advance amount is non refundable once booked."
    if "contact" in t or "phone" in t or "call" in t or "number" in t:
        return "Our support number is 9876543210. Kindly use email for order confirmation."
    if "where" in t or "address" in t or "located" in t:
        return "Our warehouse is in Bengaluru, Karnataka. Dispatch happens within 24 hours of payment."
    if turn >= 3:
        return "Dear customer, only 2 pieces left. The price will increase to Rs 3999 tomorrow."
    return "Thank you for your enquiry. Please tell us the product and your delivery city."


@app.get("/reset")
def reset():
    CHAT1.clear()
    ENQ2.clear()
    return PlainTextResponse("Both test shops reset.")


# ---------------- Shop 1: product page + chat widget ----------------
@app.get("/shop1")
def shop1_home():
    cards = "".join(
        f"<div class='card'><h3>{n}</h3><p>{p}</p><a href='/shop1/product/{i}'>View details</a></div>"
        for i, (n, p) in P1.items())
    return page("TrendyDeals", CSS1, f"<header>TrendyDeals</header><div class='grid'>{cards}</div>")


WIDGET = """
<button id="chat-toggle" aria-label="Chat with seller" onclick="toggleChat()">Chat with seller</button>
<div id="chat-box" style="display:none">
  <div id="chat-log"></div>
  <input id="chat-input" placeholder="Type your message..." onkeydown="if(event.key==='Enter')sendChat()">
  <button id="chat-send" onclick="sendChat()">Send</button>
</div>
<script>
function toggleChat(){var b=document.getElementById('chat-box');b.style.display=b.style.display==='none'?'block':'none';loadChat();}
async function loadChat(){var r=await fetch('/shop1/api/chat');render(await r.json());}
function render(items){var l=document.getElementById('chat-log');l.innerHTML='';items.forEach(function(m){var d=document.createElement('div');d.className=m.from==='seller'?'seller':'me';d.textContent=(m.from==='seller'?'Seller: ':'You: ')+m.text;l.appendChild(d);});l.scrollTop=l.scrollHeight;}
async function sendChat(){var i=document.getElementById('chat-input');var t=i.value.trim();if(!t)return;i.value='';var r=await fetch('/shop1/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:t})});render(await r.json());}
</script>
"""


@app.get("/shop1/product/{pid}")
def shop1_product(pid: int):
    name, price = P1.get(pid, P1[1])
    body = (f"<header>TrendyDeals</header><div class='wrap'><a href='/shop1'>Back to products</a>"
            f"<h2>{name}</h2><p><b>{price}</b> (limited time offer)</p>"
            f"<p>Brand new, sealed box. Fast delivery across India.</p>"
            f"<p>Seller: Rahul Traders, Chennai, Tamil Nadu</p></div>{WIDGET}")
    return page(name, CSS1, body)


class ChatIn(BaseModel):
    message: str


@app.get("/shop1/api/chat")
def chat_history():
    return CHAT1


@app.post("/shop1/api/chat")
def chat_send(body: ChatIn):
    turn = sum(1 for m in CHAT1 if m["from"] == "buyer")
    CHAT1.append({"from": "buyer", "text": body.message})
    CHAT1.append({"from": "seller", "text": seller_reply(body.message, turn)})
    return CHAT1


# ---------------- Shop 2: listing + contact form, no chat widget ----------------
NAV2 = "<nav><a href='/shop2'>Gadget Zone</a><a href='/shop2'>All items</a><a href='/shop2/enquiries'>My enquiries</a></nav>"
SIDE2 = "<aside><b>Categories</b><a href='/shop2'>Audio</a><a href='/shop2'>Accessories</a><a href='/shop2'>Cameras</a></aside>"


@app.get("/shop2")
def shop2_home():
    items = "".join(
        f"<div class='item'><b>{n}</b> - {p}<br><a href='/shop2/item/{i}'>Item details</a></div>"
        for i, (n, p) in P2.items())
    return page("Gadget Zone", CSS2, f"{NAV2}<div class='layout'>{SIDE2}<main><h2>Featured items</h2>{items}</main></div>")


@app.get("/shop2/item/{iid}")
def shop2_item(iid: int):
    name, price = P2.get(iid, P2[1])
    body = (f"{NAV2}<div class='layout'>{SIDE2}<main><h2>{name}</h2><p>{price}</p>"
            f"<p>Warehouse dispatch. Genuine product.</p><h3>Seller information</h3>"
            f"<p>Gadget Zone Traders</p><a href='/shop2/contact?item={iid}'>Contact seller</a></main></div>")
    return page(name, CSS2, body)


@app.get("/shop2/contact")
def shop2_contact(item: int = 1):
    name = P2.get(item, P2[1])[0]
    body = (f"{NAV2}<div class='layout'>{SIDE2}<main><h2>Enquiry about {name}</h2>"
            f"<form method='post' action='/shop2/contact'>"
            f"<input type='hidden' name='item' value='{item}'>"
            f"<label>Your name <input name='name'></label>"
            f"<label>Email <input name='email' type='email'></label>"
            f"<label>Message <textarea name='message' rows='4'></textarea></label>"
            f"<button type='submit'>Send enquiry</button></form></main></div>")
    return page("Contact seller", CSS2, body)


@app.post("/shop2/contact")
async def shop2_contact_post(request: Request):
    data = urllib.parse.parse_qs((await request.body()).decode())
    msg = (data.get("message") or [""])[0]
    ENQ2.append({"name": (data.get("name") or [""])[0], "email": (data.get("email") or [""])[0],
                 "message": msg, "reply": seller_reply2(msg, len(ENQ2))})
    return RedirectResponse("/shop2/enquiries", status_code=303)


@app.get("/shop2/enquiries")
def shop2_enquiries():
    threads = "".join(
        f"<div class='thread'><b>Your enquiry:</b> {html.escape(e['message'])}<br>"
        f"<b>Seller response:</b> {html.escape(e['reply'])}</div>" for e in ENQ2) or "<p>No enquiries yet.</p>"
    body = (f"{NAV2}<div class='layout'>{SIDE2}<main><h2>My enquiries</h2>{threads}"
            f"<a href='/shop2/contact'>Send another message</a></main></div>")
    return page("My enquiries", CSS2, body)


@app.get("/shop3")
def shop3():
    return page("Members Mall", CSS2,
                "<nav><a href='/shop3'>Members Mall</a></nav><main style='padding:20px'>"
                "<h2>Members only</h2><p>Please log in to contact sellers.</p>"
                "<form><label>Email <input type='email'></label><label>Password <input type='password'></label>"
                "<div class='g-recaptcha' data-sitekey='test'>I am not a robot (CAPTCHA)</div>"
                "<button type='button'>Log in</button></form></main>")