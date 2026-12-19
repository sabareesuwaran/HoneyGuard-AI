# HoneyGuard-AI
## Screenshots
![HoneyGuard AI dashboard](screenshots/screenshots.png)

An AI-powered interaction honeypot that safely engages suspected scammers, extracts evidence, and correlates cases for investigators, with human approval at every step.

Built for the TN Police Hackathon 2026-27 (Problem: AI-powered interaction honeypot).

## Key features
- **Jarvis-style command chat**: the investigator types or speaks a command, a local LLM turns it into a structured action.
- **Approval before every action**: nothing runs until the investigator approves, edits, or rejects an action card. Every decision is written to an audit log.
- **Live agent activity feed**: shows what the extraction and correlation agents are doing.
- **Evidence extraction**: identifiers such as UPI IDs, phone numbers and links are linked back to their source message.
- **Cross-conversation correlation and case suggestions**: matches are suggested, and the investigator decides whether to link cases. Nothing is concluded automatically.
- **Adaptive web agent**: interacts with e-commerce test sites that are built differently, and stops at login and CAPTCHA pages.
- **Pause and takeover**: the investigator can pause the AI and take over the conversation.
- **Reports and evidence integrity**: PDF/CSV exports with SHA-256 hashes, including website interactions with screenshot hashes.
- **Offline-capable AI**: runs on a local model through Ollama, so sensitive data is not sent to third-party AI services.

## Integration status
| Platform | Status |
|---|---|
| Telegram | Live and tested |
| E-commerce test sites (2 + a login/CAPTCHA page) | Implemented on test sites |
| WhatsApp | Pending Meta access |
| Other platforms | Not implemented |

## Tech stack
FastAPI, Streamlit, SQLite, Ollama (Qwen 2.5), Telegram Bot API, Python.

## Setup
1. Install Python and [Ollama](https://ollama.com), then pull the model:
   ```
   ollama pull qwen2.5:3b
   ```
2. Create a virtual environment and install packages:
   ```
   pip install -r requirements.txt
   ```
3. Create a `.env` file in the project root:
   ```
   TELEGRAM_BOT_TOKEN=your_token_here
   ```
4. Start the backend (from the `backend` folder):
   ```
   uvicorn main:app --reload
   ```
5. Start the dashboard (from the `frontend` folder):
   ```
   streamlit run app.py
   ```

## Demo flow
Approve an action, the scammer makes an unexpected disclosure, the AI sends an adaptive follow-up, identifiers are extracted, a cross-platform match is suggested, the investigator pauses and takes over, and a PDF/CSV report is generated.

## Safeguards
- The AI persona never promises, sends or requests real money.
- Original messages are stored unchanged and kept separate from AI summaries.
- Exports are SHA-256 hashed.
- Correlation results are suggestions that need investigator approval.

## Limitations
- WhatsApp is not connected yet because it needs Meta approval.
- Web interactions are tested only on our own test sites.
- The local 3B model is slow on laptops without a GPU.
- Prototype for a hackathon, not production-ready.

## Author
Sabareesuwaran K, ECE, Panimalar Engineering College
