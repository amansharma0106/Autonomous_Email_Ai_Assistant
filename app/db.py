"""SQLite task store. UNIQUE keys give us idempotency and duplicate prevention."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails(
  id TEXT PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL,
  analysis TEXT, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, email_id TEXT NOT NULL, description TEXT NOT NULL,
  due_date TEXT, owner TEXT, done INTEGER NOT NULL DEFAULT 0,
  UNIQUE(email_id, description));
CREATE TABLE IF NOT EXISTS actions(
  id INTEGER PRIMARY KEY, email_id TEXT NOT NULL, kind TEXT NOT NULL,
  payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  result TEXT, updated_at TEXT NOT NULL, UNIQUE(email_id, kind));
CREATE TABLE IF NOT EXISTS logs(
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, step TEXT NOT NULL,
  ok INTEGER NOT NULL, ms INTEGER NOT NULL, detail TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:          # commits, or rolls back on error
            yield conn
    finally:
        conn.close()


def init():
    with connect() as c:
        c.executescript(SCHEMA)


def query(sql, args=()):
    with connect() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def execute(sql, args=()) -> int:
    """Run a write and return the number of rows changed."""
    with connect() as c:
        return c.execute(sql, args).rowcount


def log(step, ok, ms=0, detail=""):
    execute("INSERT INTO logs(at,step,ok,ms,detail) VALUES(?,?,?,?,?)",
            (now(), step, int(ok), ms, detail[:300]))


def add_action(email_id, kind, payload):
    execute("INSERT OR IGNORE INTO actions(email_id,kind,payload,updated_at) VALUES(?,?,?,?)",
            (email_id, kind, json.dumps(payload), now()))
