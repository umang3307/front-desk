"""SQLite storage. Every row belongs to a workspace, so demo visitors never see each other's data."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, workspace TEXT, state TEXT DEFAULT '{}', created REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, role TEXT, body TEXT, created REAL);
CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, service TEXT, day TEXT, hour INTEGER,
  name TEXT, phone TEXT, status TEXT DEFAULT 'booked', created REAL);
CREATE UNIQUE INDEX IF NOT EXISTS one_patient_per_slot ON appointments(workspace, day, hour) WHERE status='booked';
CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, question TEXT, lang TEXT, phone TEXT,
  answer TEXT, created REAL);
CREATE TABLE IF NOT EXISTS taught(id INTEGER PRIMARY KEY, workspace TEXT, lang TEXT, question TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS hits(who TEXT, at REAL);
CREATE INDEX IF NOT EXISTS hits_who ON hits(who, at);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session, id);
"""


@contextmanager
def connect():
    db = sqlite3.connect(os.environ.get("DATABASE", "frontdesk.db"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:  # commit on success, roll back on error
            yield db
    finally:
        db.close()


def init():
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)


def say(db, session, workspace, role, **body):
    cursor = db.execute("INSERT INTO messages(session,workspace,role,body,created) VALUES(?,?,?,?,?)",
                        (session, workspace, role, json.dumps(body, ensure_ascii=False), time.time()))
    return cursor.lastrowid


def allow(db, who, limit, seconds):
    """Sliding-window rate limit."""
    cutoff = time.time() - seconds
    db.execute("DELETE FROM hits WHERE at<?", (time.time() - 3600,))
    used = db.execute("SELECT count(*) FROM hits WHERE who=? AND at>?", (who, cutoff)).fetchone()[0]
    if used >= limit:
        return False
    db.execute("INSERT INTO hits VALUES(?,?)", (who, time.time()))
    return True


def forget_old(db, hours=24):
    old = "SELECT workspace FROM sessions WHERE created<?"
    cutoff = (time.time() - hours * 3600,)
    for table in ("messages", "appointments", "gaps", "taught"):
        db.execute(f"DELETE FROM {table} WHERE workspace IN ({old})", cutoff)
    db.execute("DELETE FROM sessions WHERE created<?", cutoff)
