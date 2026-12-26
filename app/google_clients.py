"""Real Gmail + Calendar access, and in-memory fakes with the same methods."""
import base64
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr

from . import config
from .models import Email

SCOPES = [  # least privilege: no full-mailbox or full-calendar access
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
]


def _credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if config.TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(config.TOKEN_FILE, SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        creds = InstalledAppFlow.from_client_secrets_file(
            config.CREDENTIALS_FILE, SCOPES).run_local_server(port=0)
    fd = os.open(config.TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(creds.to_json())
    return creds


def _service(api, version):
    from googleapiclient.discovery import build
    # a new service per call: the underlying HTTP client is not thread-safe
    return build(api, version, credentials=_credentials(), cache_discovery=False)


def _plain_text(part) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    return "\n".join(filter(None, (_plain_text(p) for p in part.get("parts", []))))


class Gmail:
    def list_ids(self, limit=20):
        res = _service("gmail", "v1").users().messages().list(
            userId="me", q="in:inbox newer_than:2d", maxResults=limit).execute(num_retries=3)
        return [m["id"] for m in res.get("messages", [])]

    def get(self, message_id) -> Email:
        msg = _service("gmail", "v1").users().messages().get(
            userId="me", id=message_id, format="full").execute(num_retries=3)
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        name, address = parseaddr(headers.get("from", ""))
        automated = "list-unsubscribe" in headers or bool(re.search(r"no-?reply", address, re.I))
        received = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, timezone.utc)
        return Email(id=msg["id"], thread_id=msg["threadId"], sender=address, sender_name=name,
                     subject=headers.get("subject", ""),
                     body=(_plain_text(msg["payload"]) or msg.get("snippet", ""))[:config.MAX_BODY_CHARS],
                     received_at=received.isoformat(),
                     message_id=headers.get("message-id", ""), automated=automated)

    def send_reply(self, payload):
        mime = EmailMessage()
        mime["To"] = payload["to"]
        mime["Subject"] = payload["subject"]
        if payload.get("message_id"):
            mime["In-Reply-To"] = mime["References"] = payload["message_id"]
        mime.set_content(payload["body"])
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
        # no automatic retry: a retried send could deliver the email twice
        sent = _service("gmail", "v1").users().messages().send(
            userId="me", body={"raw": raw, "threadId": payload["thread_id"]}).execute()
        return sent["id"]


class Calendar:
    def busy(self, start: datetime, end: datetime):
        res = _service("calendar", "v3").freebusy().query(body={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(),
            "items": [{"id": "primary"}]}).execute(num_retries=3)
        calendar = res["calendars"]["primary"]
        if calendar.get("errors"):
            raise RuntimeError("Calendar availability lookup failed")
        return [(datetime.fromisoformat(b["start"].replace("Z", "+00:00")),
                 datetime.fromisoformat(b["end"].replace("Z", "+00:00")))
                for b in calendar["busy"]]

    def create_event(self, payload):
        from googleapiclient.errors import HttpError
        # deterministic id: creating the same event twice is rejected by Google
        event_id = hashlib.sha256(payload["email_id"].encode()).hexdigest()[:32]
        try:
            _service("calendar", "v3").events().insert(
                calendarId="primary", sendUpdates="all", body={
                    "id": event_id, "summary": payload["title"],
                    "start": {"dateTime": payload["start"]},
                    "end": {"dateTime": payload["end"]},
                    "attendees": [{"email": a} for a in payload["attendees"]],
                }).execute()
        except HttpError as error:
            if error.resp.status != 409:     # 409 = already created
                raise
        return event_id


class FakeGmail:
    def __init__(self):
        now = datetime.now(config.TIMEZONE)
        rows = json.loads((config.ROOT / "sample_data" / "emails.json").read_text(encoding="utf-8"))
        self.emails = {r["id"]: Email(thread_id=r["id"], received_at=now.isoformat(),
                                      **{k: v for k, v in r.items() if k != "expected"})
                       for r in rows}
        self.sent = []

    def list_ids(self, limit=20):
        return list(self.emails)[:limit]

    def get(self, message_id):
        return self.emails[message_id]

    def send_reply(self, payload):
        self.sent.append(payload)
        return f"demo-sent-{len(self.sent)}"


class FakeCalendar:
    def __init__(self):
        tomorrow = datetime.now(config.TIMEZONE) + timedelta(days=1)
        start = tomorrow.replace(hour=11, minute=0, second=0, microsecond=0)
        self.events = [(start, start + timedelta(hours=1))]   # busy tomorrow 11-12

    def busy(self, start, end):
        return [(s, e) for s, e in self.events if s < end and e > start]

    def create_event(self, payload):
        self.events.append((datetime.fromisoformat(payload["start"]),
                            datetime.fromisoformat(payload["end"])))
        return f"demo-event-{len(self.events)}"


def get_clients():
    return (FakeGmail(), FakeCalendar()) if config.DEMO_MODE else (Gmail(), Calendar())
