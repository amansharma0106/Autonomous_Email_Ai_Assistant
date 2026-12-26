"""Ingest -> classify/extract -> store -> check calendar -> propose actions."""
import json
import re
import time
from datetime import datetime, timedelta

from . import config, db
from .models import Email

MAX_ATTEMPTS = 3


def clean(body: str) -> str:
    """Drop quoted history and extra blank lines before sending text to the LLM."""
    lines = []
    for line in body.splitlines():
        if re.match(r"On .+ wrote:\s*$", line):
            break
        if not line.startswith(">"):
            lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:config.MAX_BODY_CHARS]


def next_free_slot(calendar, start: datetime, length: timedelta):
    """First free 30-minute-aligned slot in working hours (Mon-Fri 9-18), within 7 days."""
    slot = start.astimezone(config.TIMEZONE)
    slot = slot.replace(minute=30 if slot.minute >= 30 else 0, second=0, microsecond=0)
    limit = slot + timedelta(days=7)
    busy = calendar.busy(slot, limit)
    while slot < limit:
        slot += timedelta(minutes=30)
        day_end = slot.replace(hour=18, minute=0)
        if (slot.weekday() < 5 and slot.hour >= 9 and slot + length <= day_end
                and not any(s < slot + length and e > slot for s, e in busy)):
            return slot
    return None


def check_meeting(calendar, meeting):
    """Return (event_window or None, sentence describing availability)."""
    start = datetime.fromisoformat(meeting.start)
    if start.tzinfo is None:
        start = start.replace(tzinfo=config.TIMEZONE)
    start = start.astimezone(config.TIMEZONE)
    length = timedelta(minutes=meeting.duration_minutes)
    if start <= datetime.now(config.TIMEZONE):
        return None, "The proposed time has already passed. Could you suggest another time?"
    when = f"{start:%A, %d %B at %I:%M %p}"
    if not calendar.busy(start, start + length):
        return (start, start + length), f"I am available on {when}."
    other = next_free_slot(calendar, start, length)
    if other:
        return None, f"I am busy on {when}. Would {other:%A, %d %B at %I:%M %p} work?"
    return None, f"I am busy on {when}. Could you suggest another time?"


def process(email: Email, llm, calendar):
    email = email.model_copy(update={"body": clean(email.body)})
    analysis = llm.analyze(email)

    availability, window = "No meeting was proposed.", None
    if analysis.meeting and not email.automated:
        window, availability = check_meeting(calendar, analysis.meeting)

    reply = None
    if analysis.needs_reply and not email.automated and analysis.intent != "spam":
        reply = llm.draft(email, analysis, availability)

    # Recipients come from the email headers, never from the model's output,
    # so a prompt injection cannot redirect mail to an attacker.
    if window:
        db.add_action(email.id, "create_event", {
            "email_id": email.id, "title": analysis.meeting.title,
            "start": window[0].isoformat(), "end": window[1].isoformat(),
            "attendees": [email.sender]})
    if reply:
        subject = email.subject if email.subject.lower().startswith("re:") else f"Re: {email.subject}"
        db.add_action(email.id, "send_reply", {
            "to": email.sender, "subject": " ".join(subject.split()), "body": reply,
            "thread_id": email.thread_id, "message_id": email.message_id})
    for task in analysis.tasks:
        db.execute("INSERT OR IGNORE INTO tasks(email_id,description,due_date,owner) VALUES(?,?,?,?)",
                   (email.id, task.description, task.due_date, task.owner))
    return analysis


def run_once(gmail, llm, calendar) -> int:
    """One polling cycle. Safe to run repeatedly: finished emails are skipped."""
    processed = 0
    for message_id in gmail.list_ids():
        rows = db.query("SELECT status, attempts FROM emails WHERE id=?", (message_id,))
        if rows and (rows[0]["status"] == "done" or rows[0]["attempts"] >= MAX_ATTEMPTS):
            continue
        started = time.perf_counter()
        try:
            email = gmail.get(message_id)
            db.execute("INSERT OR IGNORE INTO emails(id,data,status,created_at) VALUES(?,?,'new',?)",
                       (email.id, email.model_dump_json(), db.now()))
            analysis = process(email, llm, calendar)
            db.execute("UPDATE emails SET status='done', analysis=? WHERE id=?",
                       (json.dumps(analysis.model_dump()), message_id))
            db.log("process_email", True, int((time.perf_counter() - started) * 1000), message_id)
            processed += 1
        except Exception as error:   # one bad email must not stop the batch
            db.execute("UPDATE emails SET status='failed', attempts=attempts+1 WHERE id=?", (message_id,))
            # log the error type only, so email text and secrets stay out of logs
            db.log("process_email", False, int((time.perf_counter() - started) * 1000),
                   f"{message_id}: {type(error).__name__}")
    return processed
