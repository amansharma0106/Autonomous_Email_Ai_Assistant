"""Pydantic schemas. The LLM's JSON must pass these before the app trusts it."""
from typing import Literal

from pydantic import BaseModel, Field


class Email(BaseModel):
    id: str
    thread_id: str
    sender: str              # bare email address
    sender_name: str = ""
    subject: str = ""
    body: str = ""
    received_at: str         # ISO 8601
    message_id: str = ""     # RFC Message-ID header, used for threading replies
    automated: bool = False  # newsletter / no-reply mail


class Task(BaseModel):
    description: str = Field(max_length=300)
    due_date: str | None = None
    owner: str | None = None


class Meeting(BaseModel):
    title: str = Field(max_length=150)
    start: str = Field(description="ISO 8601 with UTC offset")
    duration_minutes: int = Field(default=30, ge=15, le=240)


class Analysis(BaseModel):
    category: Literal["work", "personal", "promotion", "other"]
    priority: Literal["high", "medium", "low"]
    intent: Literal["meeting_request", "task_request", "question", "fyi", "spam"]
    summary: str = Field(max_length=500)
    tasks: list[Task] = Field(default_factory=list, max_length=10)
    people: list[str] = Field(default_factory=list, max_length=20)
    meeting: Meeting | None = None
    needs_reply: bool = False


class Draft(BaseModel):
    reply: str = Field(max_length=3000)
