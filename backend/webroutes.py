import importlib.util
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from db import db, audit, now, get_setting

router = APIRouter()
BACKEND = Path(__file__).resolve().parent
LOGS = BACKEND.parent / "logs"


class WebIn(BaseModel):
    url: str
    case_ref: str = ""
    objective: str = ""
    turns: int = 3


def web_status():
    if importlib.util.find_spec("playwright") is None:
        return {"platform": "E-commerce", "status": "Error", "detail": "Playwright is not installed"}
    with db() as c:
        done = c.execute("SELECT COUNT(*) AS n FROM web_runs WHERE status='completed'").fetchone()["n"]
    if done:
        return {"platform": "E-commerce", "status": "Connected",
                "detail": f"adaptive browser agent, {done} completed engagement(s) on authorised test sites"}
    return {"platform": "E-commerce", "status": "Pending Approval",
            "detail": "agent installed, no successful engagement recorded yet"}


@router.post("/webagent/request")
def request_run(body: WebIn):
    u = urlparse(body.url.strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise HTTPException(400, "Enter a full address starting with http:// or https://")
    case_ref = body.case_ref or get_setting("active_case", "UNASSIGNED")
    turns = max(1, min(body.turns, 8))
    with db() as c:
        cur = c.execute("INSERT INTO web_runs (url, case_ref, objective, turns, status, created_at) "
                        "VALUES (?,?,?,?,?,?)", (body.url.strip(), case_ref, body.objective, turns,
                                                  "pending_approval", now()))
        rid = cur.lastrowid
    audit("investigator", "web_engagement_requested", f"run {rid}: {body.url} (case {case_ref}, {turns} messages)")
    return {"id": rid}


@router.get("/webagent/runs")
def list_runs():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM web_runs ORDER BY id DESC LIMIT 15")]


@router.post("/webagent/{rid}/approve")
def approve_run(rid: int):
    with db() as c:
        r = c.execute("SELECT * FROM web_runs WHERE id=?", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "Run not found")
        if r["status"] != "pending_approval":
            raise HTTPException(400, "This run is not awaiting approval")
        c.execute("UPDATE web_runs SET status='running', detail='Starting browser agent' WHERE id=?", (rid,))
    audit("investigator", "web_engagement_approved", f"run {rid}: {r['url']}")
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f"webagent_{rid}.log", "w")
    subprocess.Popen([sys.executable, "webagent.py", str(rid)], cwd=str(BACKEND),
                     stdout=log, stderr=subprocess.STDOUT)
    return {"status": "running"}


@router.post("/webagent/{rid}/reject")
def reject_run(rid: int):
    with db() as c:
        c.execute("UPDATE web_runs SET status='rejected', finished_at=? WHERE id=? AND status='pending_approval'",
                  (now(), rid))
    audit("investigator", "web_engagement_rejected", f"run {rid}")
    return {"status": "rejected"}


@router.post("/webagent/{rid}/stop")
def stop_run(rid: int):
    with db() as c:
        r = c.execute("SELECT conversation_id FROM web_runs WHERE id=?", (rid,)).fetchone()
        c.execute("UPDATE web_runs SET status='stopped', detail='Stopped by the investigator', finished_at=? "
                  "WHERE id=? AND status='running'", (now(), rid))
        if r and r["conversation_id"]:
            c.execute("UPDATE conversations SET status='completed' WHERE id=?", (r["conversation_id"],))
    audit("investigator", "web_engagement_stopped", f"run {rid}")
    return {"status": "stopped"}


@router.get("/webagent/{rid}/steps")
def run_steps(rid: int):
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, step, ts, page_url, action, detail, sha256 FROM web_interactions "
            "WHERE run_id=? ORDER BY id", (rid,))]


@router.get("/webagent/shot/{iid}")
def get_shot(iid: int):
    with db() as c:
        r = c.execute("SELECT screenshot FROM web_interactions WHERE id=?", (iid,)).fetchone()
    if not r or not r["screenshot"] or not Path(r["screenshot"]).exists():
        raise HTTPException(404, "Screenshot not found")
    return FileResponse(r["screenshot"])