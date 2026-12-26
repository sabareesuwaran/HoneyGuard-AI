import time
import requests

BASE = "http://127.0.0.1:8000/webhook/whatsapp"

r = requests.get(BASE, params={"hub.mode": "subscribe",
                               "hub.verify_token": "honeyguard-verify-123", "hub.challenge": "12345"})
print("handshake:", r.status_code, r.text)

payload = {"entry": [{"changes": [{"value": {
    "contacts": [{"wa_id": "919999900001", "profile": {"name": "SIMULATED test sender"}}],
    "messages": [{"from": "919999900001", "id": f"wamid.TEST{int(time.time())}",
                  "timestamp": str(int(time.time())), "type": "text",
                  "text": {"body": "Invest now, pay to UPI scammer@ybl or call 9876543210"}}]}}]}]}
r = requests.post(BASE, json=payload)
print("message:", r.status_code, r.text)