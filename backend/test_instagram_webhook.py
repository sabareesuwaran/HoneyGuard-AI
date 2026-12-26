import time
import requests

BASE = "http://127.0.0.1:8000/webhook/instagram"
r = requests.get(BASE, params={"hub.mode": "subscribe",
                               "hub.verify_token": "honeyguard-verify-123", "hub.challenge": "777"})
print("handshake:", r.status_code, r.text)

payload = {"object": "instagram", "entry": [{"id": "ACCOUNT", "messaging": [{
    "sender": {"id": "SIMULATED_ig_user"}, "recipient": {"id": "ACCOUNT"},
    "timestamp": int(time.time() * 1000),
    "message": {"mid": f"mid.TEST{int(time.time())}",
                "text": "Great returns on our page, pay UPI scammer@ybl or call 9876543210"}}]}]}
r = requests.post(BASE, json=payload)
print("message:", r.status_code, r.text)