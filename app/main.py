
"""FastAPI app: background worker, JSON API and dashboard."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import actions, config, db, google_clients, llm, pipeline

CSRF_TOKEN = secrets.token_urlsafe(32)
state = {}
sync_lock = asyncio.Lock()


async def sync():
    async with sync_lock:
        return await asyncio.to_thread(
            pipeline.run_once, state["gmail"], state["llm"], state["calendar"]
        )


async def worker():
    while True:
        try:
            await sync()
        except Exception as error:
            db.log("sync", False, detail=type(error).__name__)
        await asyncio.sleep(config.POLL_SECONDS)


@asynccontextmanager
async def lifespan(app):
    db.init()
    state["gmail"], state["calendar"] = google_clients.get_clients()
    state["llm"] = llm.get_llm()
    task = asyncio.create_task(worker())
    yield
    task.cancel()


app = FastAPI(title="Email AI Assistant", lifespan=lifespan)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        "localhost",
        "127.0.0.1",
        "testserver",
        "autonomous-email-ai-assistant.onrender.com"
    ]
)


def csrf(x_csrf_token: str = Header("")):
    if not secrets.compare_digest(x_csrf_token.encode(), CSRF_TOKEN.encode()):
        raise HTTPException(403, "Bad CSRF token")


class Approval(BaseModel):
    body: str | None = None


@app.get("/", response_class=HTMLResponse)
def dashboard():
    page = (config.ROOT / "app" / "dashboard.html").read_text(encoding="utf-8")
    return page.replace("__CSRF__", CSRF_TOKEN)


@app.get("/api/state")
def get_state():
    emails = [{**json.loads(r["data"]), "status": r["status"],
               "analysis": json.loads(r["analysis"]) if r["analysis"] else None}
              for r in db.query("SELECT * FROM emails ORDER BY created_at DESC LIMIT 50")]
    pending = [{**r, "payload": json.loads(r["payload"])}
               for r in db.query("SELECT * FROM actions ORDER BY id DESC LIMIT 50")]
    return {"demo": config.DEMO_MODE, "emails": emails, "actions": pending,
            "tasks": db.query("SELECT * FROM tasks ORDER BY done, id DESC LIMIT 100")}


@app.get("/api/metrics")
def metrics():
    return db.query("SELECT step, COUNT(*) total, SUM(1-ok) failures, "
                    "CAST(AVG(ms) AS INTEGER) avg_ms FROM logs GROUP BY step")


@app.post("/api/sync", dependencies=[Depends(csrf)])
async def sync_now():
    return {"processed": await sync()}


@app.post("/api/actions/{action_id}/approve", dependencies=[Depends(csrf)])
def approve(action_id: int, approval: Approval):
    try:
        return {"result": actions.approve(action_id, state["gmail"], state["calendar"], approval.body)}
    except actions.Conflict as error:
        raise HTTPException(409, str(error))
    except Exception:
        raise HTTPException(502, "Action failed. Check Gmail/Calendar before trying anything else.")


@app.post("/api/actions/{action_id}/reject", dependencies=[Depends(csrf)])
def reject(action_id: int):
    try:
        actions.reject(action_id)
    except actions.Conflict as error:
        raise HTTPException(409, str(error))
    return {"ok": True}


@app.post("/api/tasks/{task_id}/toggle", dependencies=[Depends(csrf)])
def toggle(task_id: int):
    db.execute("UPDATE tasks SET done=1-done WHERE id=?", (task_id,))
    return {"ok": True}
