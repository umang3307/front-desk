"""SQLite storage. Every row belongs to a workspace, so demo visitors never see each other's data."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager

import booking

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, workspace TEXT, state TEXT DEFAULT '{}', lang TEXT DEFAULT 'en', created REAL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, role TEXT, body TEXT, created REAL);
CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, service TEXT, day TEXT, hour INTEGER,
  name TEXT, phone TEXT, status TEXT DEFAULT 'booked', created REAL, dentist TEXT DEFAULT '', changed REAL, reminded REAL, confirmed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, session TEXT, workspace TEXT, question TEXT, lang TEXT, phone TEXT,
  answer TEXT, asked INTEGER DEFAULT 0, private INTEGER DEFAULT 0, created REAL, urgent INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS taught(id INTEGER PRIMARY KEY, workspace TEXT, lang TEXT, question TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS edits(id INTEGER PRIMARY KEY, workspace TEXT, lang TEXT, section TEXT, body TEXT, UNIQUE(workspace, lang, section));
CREATE TABLE IF NOT EXISTS away(workspace TEXT, day TEXT, dentist TEXT, name TEXT, UNIQUE(workspace, day, dentist));
CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY, workspace TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, job TEXT, done INTEGER DEFAULT 0, at REAL);
CREATE TABLE IF NOT EXISTS hits(who TEXT, at REAL);
CREATE INDEX IF NOT EXISTS hits_at ON hits(at);
CREATE INDEX IF NOT EXISTS hits_who ON hits(who, at);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session, id);
CREATE INDEX IF NOT EXISTS messages_workspace ON messages(workspace, id);
CREATE INDEX IF NOT EXISTS gaps_workspace ON gaps(workspace);
CREATE INDEX IF NOT EXISTS sessions_workspace ON sessions(workspace);
CREATE INDEX IF NOT EXISTS taught_workspace ON taught(workspace, lang);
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


def init(first_dentist=""):
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        for table, column in (
            ("appointments", "dentist TEXT DEFAULT ''"),
            ("appointments", "changed REAL"),
            ("appointments", "reminded REAL"),
            ("appointments", "confirmed INTEGER DEFAULT 0"),
            ("appointments", "reason TEXT DEFAULT ''"),
            ("gaps", "urgent INTEGER DEFAULT 0"),
        ):
            if column.split()[0] not in {
                r["name"] for r in db.execute(f"PRAGMA table_info({table})")
            }:  # a database made by an earlier version
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        db.execute("DROP INDEX IF EXISTS one_patient_per_slot")
        db.execute(
            "UPDATE appointments SET dentist=? WHERE dentist=''", (first_dentist,)
        )  # older visits had no dentist, and at most one an hour
        # One patient per dentist and hour. A time reception has blocked counts as taken. The database itself refuses a second one.
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS one_patient_per_dentist ON appointments(workspace, dentist, day, hour) WHERE status IN ('booked', 'blocked')"
        )


def keep_days_off(db, workspace):
    """On a dentist's day off, an hour that comes free is closed as well. Runs after every change that can free one."""
    for off in db.execute(
        "SELECT * FROM away WHERE workspace=? AND day>=?", (workspace, str(booking.now().date()))
    ).fetchall():
        for hour in booking.open_slots(booking.date.fromisoformat(off["day"]), ()):
            db.execute(
                """INSERT OR IGNORE INTO appointments(session,workspace,service,day,hour,dentist,name,phone,status,created,changed)
                   VALUES('desk',?,NULL,?,?,?,?,'','blocked',?,?)""",
                (workspace, off["day"], hour, off["dentist"], off["name"], time.time(), time.time()),
            )


def say(db, session, workspace, role, at=None, /, **body):
    cursor = db.execute(
        "INSERT INTO messages(session,workspace,role,body,created) VALUES(?,?,?,?,?)",
        (session, workspace, role, json.dumps(body, ensure_ascii=False), at or time.time()),
    )
    return cursor.lastrowid


def count(db, who, seconds):
    return db.execute("SELECT count(*) FROM hits WHERE who=? AND at>?", (who, time.time() - seconds)).fetchone()[0]


def allow(db, who, limit, seconds):
    """Sliding-window rate limit."""
    db.execute("DELETE FROM hits WHERE at<?", (time.time() - 3600,))
    if count(db, who, seconds) >= limit:
        return False
    db.execute("INSERT INTO hits VALUES(?,?)", (who, time.time()))
    return True


def accept(db, message_id, job):
    """Keeps a phone message before it is answered. Telegram and Meta resend one they think we missed, so the same id counts once."""
    return db.execute(
        "INSERT OR IGNORE INTO inbox(id,job,at) VALUES(?,?,?)",
        (str(message_id), json.dumps(job, ensure_ascii=False), time.time()),
    ).rowcount


def forget_old(db, hours=24):
    old = "SELECT workspace FROM sessions WHERE created<?"
    cutoff = (time.time() - hours * 3600,)
    for table in ("messages", "appointments", "gaps", "taught", "links", "edits", "away"):
        db.execute(f"DELETE FROM {table} WHERE workspace IN ({old})", cutoff)
    db.execute("DELETE FROM sessions WHERE created<?", cutoff)
    db.execute("DELETE FROM inbox WHERE at<?", cutoff)


def erase(db, token, keep=0):
    """Everything one person told the demo. On a phone the chat itself goes too, because its name is their number."""
    db.execute("DELETE FROM messages WHERE session=? AND id<>?", (token, keep))
    for table in ("appointments", "gaps"):
        db.execute(f"DELETE FROM {table} WHERE session=?", (token,))
    db.execute("DELETE FROM hits WHERE who=?", (token,))
    db.execute("UPDATE sessions SET state='{}' WHERE token=?", (token,))
    via, _, who = token.partition(":")
    if via in ("tg", "wa") and who:
        db.execute("DELETE FROM sessions WHERE token=?", (token,))
        for row in db.execute("SELECT id, job FROM inbox").fetchall():
            if [str(part) for part in json.loads(row["job"])[:2]] == [via, who]:
                db.execute("UPDATE inbox SET job='[]', done=1 WHERE id=?", (row["id"],))
