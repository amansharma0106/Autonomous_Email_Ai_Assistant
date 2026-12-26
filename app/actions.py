"""Human approval gate. Nothing is sent or created unless approve() is called."""
import json
import time
from datetime import datetime

from . import db


class Conflict(Exception):
    pass


def approve(action_id: int, gmail, calendar, body: str | None = None) -> str:
    # Atomic claim: only one request can move the action out of 'pending',
    # so a double click can never send twice.
    if not db.execute("UPDATE actions SET status='executing', updated_at=? "
                      "WHERE id=? AND status='pending'", (db.now(), action_id)):
        raise Conflict("This action was already handled")
    action = db.query("SELECT * FROM actions WHERE id=?", (action_id,))[0]
    payload = json.loads(action["payload"])
    started = time.perf_counter()
    try:
        if action["kind"] == "send_reply":
            if body and body.strip():
                payload["body"] = body.strip()[:5000]
            result = gmail.send_reply(payload)
        else:
            start, end = (datetime.fromisoformat(payload[k]) for k in ("start", "end"))
            if calendar.busy(start, end):      # calendar may have changed since proposal
                _finish(action_id, "conflict", "Slot is no longer free", payload)
                raise Conflict("That slot is no longer free")
            result = calendar.create_event(payload)
    except Conflict:
        raise
    except Exception as error:
        # Outcome may be unknown (e.g. timeout), so do not auto-retry.
        _finish(action_id, "failed", type(error).__name__, payload)
        db.log(action["kind"], False, int((time.perf_counter() - started) * 1000), type(error).__name__)
        raise
    _finish(action_id, "executed", result, payload)
    db.log(action["kind"], True, int((time.perf_counter() - started) * 1000))
    return result


def reject(action_id: int):
    if not db.execute("UPDATE actions SET status='rejected', updated_at=? "
                      "WHERE id=? AND status='pending'", (db.now(), action_id)):
        raise Conflict("This action was already handled")


def _finish(action_id, status, result, payload):
    db.execute("UPDATE actions SET status=?, result=?, payload=?, updated_at=? WHERE id=?",
               (status, result, json.dumps(payload), db.now(), action_id))
