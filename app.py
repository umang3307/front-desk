"""Front Desk: a receptionist chatbot that asks when it is unsure."""
import json
import os
import re
import secrets
import time

from flask import Flask, abort, jsonify, render_template, request

import assistant
import booking
import llm
import store

app = Flask(__name__)
if os.environ.get("BEHIND_PROXY"):  # hosts like Render pass the visitor's address in a header
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
app.json.ensure_ascii = False
store.init()

# Demo: each visitor gets a private workspace and sees both sides of the screen.
# Live: one shared workspace, and the clinic's side needs OWNER_PASSWORD.
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")
LIVE = bool(OWNER_PASSWORD)
ALLOWED_SITES = os.environ.get("ALLOWED_SITES", "'self'")


@app.after_request
def headers(response):
    frame = ALLOWED_SITES if request.path == "/chat" else "'self'"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
        f"form-action 'self'; frame-ancestors {frame}")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(429)
def problem(error):
    if request.path.startswith("/api/"):
        return jsonify(error=error.description), error.code
    return error


def session_for(db):
    token = request.headers.get("X-Session", "")
    row = db.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    return row or abort(401, "This chat has expired. Reload the page to start a new one.")


def owner_workspace(db):
    if LIVE:
        given = request.headers.get("X-Owner-Password", "")
        if not secrets.compare_digest(given.encode(), OWNER_PASSWORD.encode()):
            if not store.allow(db, f"owner:{request.remote_addr}", 10, 300):
                abort(429, "Too many attempts. Wait five minutes.")
            db.commit()
            abort(401, "Wrong password.")
        return "live"
    return session_for(db)["workspace"]


def field(name, limit):
    data = request.get_json(silent=True)
    value = data.get(name) if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        abort(400, f"'{name}' is missing.")
    if len(value) > limit:
        abort(400, f"Please keep it under {limit} characters.")
    return value.strip()


@app.get("/")
def demo():
    return render_template("owner.html" if LIVE else "demo.html", live=LIVE)


@app.get("/chat")
def chat_only():
    return render_template("chat.html")


@app.get("/healthz")
def health():
    return jsonify(ok=True, answers="gemini" if llm.enabled() else "documents")


@app.post("/api/session")
def new_session():
    token = secrets.token_urlsafe(24)
    with store.connect() as db:
        if not store.allow(db, f"new:{request.remote_addr}", 200, 600):
            abort(429, "Too many new chats. Try again in a few minutes.")
        if not LIVE:
            store.forget_old(db)
        db.execute("INSERT INTO sessions(token,workspace,created) VALUES(?,?,?)",
                   (token, "live" if LIVE else token, time.time()))
    return jsonify(token=token)


@app.post("/api/messages")
def send():
    text = field("text", 500)
    chosen = request.get_json().get("lang")
    with store.connect() as db:
        # Take the write lock first, so two quick messages can't overwrite each other's state.
        db.execute("BEGIN IMMEDIATE")
        session = session_for(db)
        if not store.allow(db, session["token"], 20, 60):
            abort(429, "That's a lot of messages. Give me a minute to catch up.")
        hindi = chosen == "hi" or re.search(r"[\u0900-\u097F]", text)
        turn = assistant.Turn(db, session, text, "hi" if hindi else "en")
        label = request.get_json().get("label")
        shown = label if text.startswith("/") and isinstance(label, str) and label else text
        store.say(db, session["token"], session["workspace"], "patient", text=shown[:500])
        replies = turn.run()
        for reply in replies if isinstance(replies, list) else [replies]:
            store.say(db, session["token"], session["workspace"], "desk", **reply)
        db.execute("UPDATE sessions SET state=? WHERE token=?", (json.dumps(turn.state, ensure_ascii=False), session["token"]))
    return jsonify(ok=True)


@app.get("/api/messages")
def read():
    after = request.args.get("after", 0, type=int)
    with store.connect() as db:
        session = session_for(db)
        rows = db.execute("SELECT * FROM messages WHERE session=? AND id>? ORDER BY id", (session["token"], after)).fetchall()
    return jsonify(messages=[{"id": r["id"], "role": r["role"], **json.loads(r["body"])} for r in rows])


@app.get("/api/desk")
def desk():
    with store.connect() as db:
        workspace = owner_workspace(db)
        visits = db.execute("SELECT * FROM appointments WHERE workspace=? AND status='booked' AND day>=? ORDER BY day,hour",
                            (workspace, str(booking.now().date()))).fetchall()
        gaps = db.execute("SELECT * FROM gaps WHERE workspace=? ORDER BY answer IS NOT NULL, id DESC LIMIT 50", (workspace,)).fetchall()
        bodies = [json.loads(r["body"]) for r in db.execute(
            "SELECT body FROM messages WHERE workspace=? AND role='desk'", (workspace,))]
    return jsonify(
        answered=sum(b.get("kind") == "answer" for b in bodies),
        visits=[{"id": v["id"], "name": v["name"], "phone": v["phone"],
                 "service": booking.SERVICES[v["service"]]["en"], "day": booking.show_day(v["day"], "en"),
                 "time": booking.show_time(v["hour"], "en")} for v in visits],
        gaps=[{"id": g["id"], "question": g["question"], "lang": g["lang"], "phone": g["phone"], "answer": g["answer"]} for g in gaps])


@app.post("/api/gaps/<int:gap_id>/answer")
def teach(gap_id):
    """The clinic answers once. The patient gets it now, and the next person gets it straight away."""
    answer = field("answer", 600)
    with store.connect() as db:
        workspace = owner_workspace(db)
        gap = db.execute("SELECT * FROM gaps WHERE id=? AND workspace=?", (gap_id, workspace)).fetchone() or abort(404, "Question not found.")
        if gap["answer"]:
            abort(400, "This question already has an answer.")
        db.execute("UPDATE gaps SET answer=? WHERE id=?", (answer, gap_id))
        # Medical questions get a personal reply, but never become a standard answer for everyone.
        if not assistant.safety.check(gap["question"]):
            db.execute("INSERT INTO taught(workspace,lang,question,answer) VALUES(?,?,?,?)",
                       (workspace, gap["lang"], gap["question"], answer))
        store.say(db, gap["session"], workspace, "desk", kind="team", chips=[],
                  text=assistant.T[gap["lang"]]["team"].format(answer=answer))
    return jsonify(ok=True)


@app.delete("/api/visits/<int:visit_id>")
def cancel(visit_id):
    with store.connect() as db:
        workspace = owner_workspace(db)
        done = db.execute("UPDATE appointments SET status='cancelled' WHERE id=? AND workspace=? AND status='booked'",
                          (visit_id, workspace)).rowcount
    return jsonify(ok=True) if done else abort(404, "Appointment not found.")


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
