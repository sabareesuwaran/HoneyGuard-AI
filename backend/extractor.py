import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
UPI = re.compile(r"(?<![\w.@])[\w.\-]{2,}@(?![\w-]+\.)[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
URL = re.compile(r"https?://[^\s<>\"']+|(?<![\w@/])www\.[^\s<>\"']+")
USERNAME = re.compile(r"(?<![\w.@])(@[A-Za-z][A-Za-z0-9_]{4,31})\b")
BTC = re.compile(r"\b(?:bc1[a-z0-9]{25,60}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b")
ETH = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
TRON = re.compile(r"\bT[a-km-zA-HJ-NP-Z1-9]{33}\b")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
BANK = re.compile(r"(?i)(?:a/c|acc(?:ount)?)\s*(?:no\.?|number|#)?\s*[:\-]?\s*(\d{9,18})")


def extract(text):
    found = []

    def add(kind, value):
        value = value.strip().rstrip(".,;:!?)")
        if value and (kind, value) not in found:
            found.append((kind, value))

    for m in EMAIL.findall(text): add("email", m)
    for m in UPI.findall(text): add("upi_id", m)
    for m in PHONE.findall(text): add("phone", re.sub(r"[\s-]", "", m))
    for m in URL.findall(text): add("url", m)
    for m in USERNAME.findall(text): add("telegram_username", m)
    for rx in (BTC, ETH, TRON):
        for m in rx.findall(text): add("crypto_wallet", m)
    for m in IFSC.findall(text): add("ifsc", m)
    for m in BANK.findall(text): add("bank_account", m)
    return found