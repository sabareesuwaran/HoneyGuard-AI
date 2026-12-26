# HoneyGuard AI

An agentic, offline-first interactive honeypot for cybercrime suspect identification and profiling.
Built for the TN Police Hackathon 2026-27 by Sabareesuwaran K and Sahaya Jarwin R
(B.E. ECE, first year, Panimalar Engineering College, Poonamallee, Chennai).

An investigator opens a case, approves an engagement, and a locally hosted AI model chats with a suspect
account within set limits. Identifiers are extracted, matched across conversations, and exported as
hashed, evidence-linked reports. The investigator can pause, take over or stop at any moment.

## Features

- Case creation with scope limits (maximum AI messages per conversation; fresh approval to go beyond)
- Investigator approval before every engagement; pause, manual takeover and stop at any time
- Local AI (Ollama, Qwen 2.5): no case data is sent to outside AI services
- Information extraction (phone, email, UPI, URLs, wallets, bank details, usernames), each linked to its source message
- Cross-conversation correlation: exact matches and weaker similarities, accepted or rejected by the investigator
- Fraud classification and suspect profiles, with cited messages, shown as investigative leads, not proof
- Evidence: write-once message records, audit log, PDF / CSV / XLSX exports with SHA-256 hashes and an integrity check
- Adaptive e-commerce browser agent (Playwright): finds a chat widget or enquiry form on its own and stops at logins or CAPTCHAs
- Aegis voice assistant: wakes on a finger snap or the word "Aegis", spoken commands, spoken replies, dictated manual replies

## Integration status

| Platform | Status |
|---|---|
| Telegram | Live, inbound (Bot API), tested end to end with test accounts |
| E-commerce websites | Implemented, tested on two self-built test shops and a login/CAPTCHA page |
| WhatsApp | Connector built, tested with simulated payloads only; live access pending |
| Instagram | Connector built, tested with simulated payloads only; live access pending |
| Messenger, X | Planned |

An integration without credentials is reported as an error or pending, never as operational.

## Requirements

- Python 3.12
- [Ollama](https://ollama.com) with the models below
- Chrome or Edge (needed for voice; speech recognition uses the browser's online speech service)
- 16 GB RAM recommended. The AI runs on CPU, so replies take a while without a GPU.

## Setup

```
python -m venv env
env\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
ollama pull qwen2.5:3b
ollama pull qwen2.5:1.5b
```

Copy `.env.example` to `.env` and fill in the values you have. For Telegram, create a bot with @BotFather
and set `TELEGRAM_BOT_TOKEN`. The bot cannot start chats, so the test account must message it first.

## Run

Start Ollama, then three terminals (with the environment activated):

```
cd backend   && python -m uvicorn main:app --reload
cd frontend  && python -m streamlit run app.py
cd testsites && python -m uvicorn server:app --port 9000      (only for the e-commerce demo)
```

Open http://localhost:8501. The database, reports and evidence folders are created automatically.

## Using it

1. Create a case on the Cases page.
2. Message the Telegram bot from a test account, open Conversations, and approve the engagement.
3. Open Web Engagements to run the browser agent against `http://127.0.0.1:9000/shop1` or `/shop2`.
4. Open Evidence Reports to export the package and verify its hashes.
5. Voice: click once on the page, snap or say "Aegis", then for example "Aegis, open conversation 3".
   Use "Calibrate snap" in the sidebar if the snap is not detected.

## Testing the WhatsApp and Instagram connectors without credentials

With the backend running: `python tests/test_whatsapp_webhook.py` and `python tests/test_instagram_webhook.py`
send simulated webhook payloads. Those conversations are test data, not live integrations.

## Safeguards

Use test accounts and consenting participants only. The system does not bypass logins, CAPTCHAs, rate limits or
messaging permissions, never asks for passwords or OTPs, never promises or sends money, and treats every AI
finding as a lead that an investigator must verify.

## Known limitations

CPU-only AI is slow. Only text messages are processed. WhatsApp, Instagram and Messenger need platform approvals.
Login, role-based access and encryption at rest are not built yet. Voice recognition needs internet and can mishear words.

## Structure

```
backend/    API, connectors, AI agents, reports
frontend/   Streamlit dashboard and the Aegis voice assistant
testsites/  two test shops and a login/CAPTCHA page for the browser agent
tests/      simulated webhook tests
samples/    sample report package built from test data
```
