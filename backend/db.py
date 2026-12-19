import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "database" / "honeyguard.db"
DB_PATH.parent.mkdir(exist_ok=True)

def get_setting(key, default=None):
    with db() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key, value):
    with db() as c:
        c.execute("INSERT INTO settings (key, value) VALUES (?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

def now():
    return datetime.now().isoformat(timespec="seconds")


def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, command TEXT, action TEXT,
            target TEXT, objective TEXT, status TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT,
            event TEXT, details TEXT);
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, chat_id TEXT,
            username TEXT, case_ref TEXT, status TEXT, created_at TEXT,
            UNIQUE(platform, chat_id));
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER,
            direction TEXT, platform_msg_id TEXT, text TEXT, ts TEXT, sender TEXT);
        CREATE TABLE IF NOT EXISTS identifiers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER,
            message_id INTEGER, type TEXT, value TEXT, classification TEXT,
            verification TEXT DEFAULT 'Pending');
        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_ref TEXT UNIQUE, category TEXT,
            suspect_handle TEXT, suspect_url TEXT, background TEXT, prior_refs TEXT,
            objective TEXT, platforms TEXT, max_ai_messages INTEGER DEFAULT 20,
            status TEXT DEFAULT 'open', created_at TEXT);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS links (
            key TEXT PRIMARY KEY, status TEXT, decided_at TEXT);
        CREATE TABLE IF NOT EXISTS analyses (
            conversation_id INTEGER PRIMARY KEY, category TEXT, confidence TEXT, summary TEXT,
            findings TEXT, status TEXT DEFAULT 'Pending', remarks TEXT DEFAULT '', created_at TEXT);
        CREATE TABLE IF NOT EXISTS exports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_ref TEXT, kind TEXT, filename TEXT,
            path TEXT, sha256 TEXT, exported_at TEXT);
        CREATE TABLE IF NOT EXISTS case_suggestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER, case_ref TEXT,
            reason TEXT, status TEXT DEFAULT 'Pending', created_at TEXT,
            UNIQUE(conversation_id, case_ref));
        CREATE TABLE IF NOT EXISTS web_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT, case_ref TEXT, objective TEXT,
            turns INTEGER DEFAULT 3, status TEXT, detail TEXT DEFAULT '', conversation_id INTEGER,
            created_at TEXT, finished_at TEXT);
        CREATE TABLE IF NOT EXISTS web_interactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, conversation_id INTEGER, step INTEGER,
            ts TEXT, page_url TEXT, action TEXT, detail TEXT, screenshot TEXT, sha256 TEXT);
        CREATE TRIGGER IF NOT EXISTS messages_no_update BEFORE UPDATE ON messages
            BEGIN SELECT RAISE(ABORT, 'original messages are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS messages_no_delete BEFORE DELETE ON messages
            BEGIN SELECT RAISE(ABORT, 'original messages are immutable'); END;
        """)


def audit(actor, event, details=""):
    with db() as c:
        c.execute("INSERT INTO audit_log (ts, actor, event, details) VALUES (?,?,?,?)",
                  (now(), actor, event, details))