"""Front Desk: a receptionist chatbot that asks when it is unsure."""

import ipaddress
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

from flask import Flask, abort, jsonify, render_template, request

import assistant
import booking
import llm
import samples
import store
import telegram
import whatsapp

app = Flask(__name__)
if os.environ.get("BEHIND_PROXY"):  # hosts like Render pass the visitor's address in a header
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
app.json.ensure_ascii = False
store.init(next(iter(booking.DENTISTS)))
telegram.start()
TURNS = [threading.Lock() for _ in range(256)]  # one message at a time per chat
BUSY = object()
# Phone messages are answered here, in order for each person, so a slow Telegram or WhatsApp never holds up the website.
LANES = [ThreadPoolExecutor(1) for _ in range(4)]

# Demo: each visitor gets a private workspace and sees both sides of the screen.
# Live: one shared workspace, and the clinic's side needs OWNER_PASSWORD.
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")
LIVE = bool(OWNER_PASSWORD)
SAMPLES = os.environ.get("SAMPLE_DATA", "1") == "1"
ALLOWED_SITES = os.environ.get("ALLOWED_SITES", "'self'")


@app.after_request
def headers(response):
    frame = ALLOWED_SITES if request.path == "/chat" else "'self'"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
        f"form-action 'self'; frame-ancestors {frame}"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(RecursionError)
@app.errorhandler(OverflowError)
@app.errorhandler(UnicodeEncodeError)
def unreadable(_error):
    return jsonify(error="That request can't be read."), 400


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(429)
def problem(error):
    if request.path.startswith("/api/"):
        return jsonify(error=error.description), error.code
    return error


def visitor():
    """The visitor's address. Render sits behind Cloudflare, which sets this header itself and overwrites anything a visitor sends."""
    address = (os.environ.get("BEHIND_PROXY") and request.headers.get("CF-Connecting-IP") or request.remote_addr or "")[
        :60
    ]
    try:  # one home or phone gets a whole block of IPv6 addresses, so count the block
        ip = ipaddress.ip_address(address)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else address
    except ValueError:
        return address


def session_for(db):
    token = request.headers.get("X-Session", "")
    if ":" in token:  # Telegram, WhatsApp and sample chats are never reachable from a browser
        abort(401, "This chat has expired. Reload the page to start a new one.")
    row = db.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    return row or abort(401, "This chat has expired. Reload the page to start a new one.")


def owner_workspace(db):
    if LIVE:
        guesses = f"owner:{visitor()}"
        if store.count(db, guesses, 300) >= 10:
            abort(429, "Too many attempts. Wait five minutes.")
        given = unquote(request.headers.get("X-Owner-Password", ""))  # encoded, so any alphabet works
        if not secrets.compare_digest(given.encode(), OWNER_PASSWORD.encode()):
            store.allow(db, guesses, 10, 300)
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
    value.encode()  # half of an emoji can't be stored
    return value.strip()


@app.get("/")
def home():
    return render_template("desk.html", live=True) if LIVE else render_template("site.html", phone=booking.PHONE_SHOWN)


@app.get("/desk")
def desk_page():
    return render_template("desk.html", live=LIVE)


@app.get("/chat")
def chat_only():
    return render_template("chat.html")


@app.get("/privacy")
def privacy():
    if LIVE:  # a real clinic needs its own policy
        abort(404)
    return render_template("privacy.html", email=os.environ.get("PRIVACY_EMAIL", "").strip())


@app.get("/healthz")
def health():
    return jsonify(
        ok=True,
        answers="gemini" if llm.enabled() else "documents",
        gemini=llm.last if llm.enabled() else "off",
        telegram=telegram.username or "off",
        whatsapp=(whatsapp.last or "on") if whatsapp.enabled() else "off",
    )


@app.post("/api/session")
def new_session():
    token = secrets.token_urlsafe(24)
    with store.connect() as db:
        if not store.allow(db, f"new:{visitor()}", 200, 600):
            abort(429, "Too many new chats. Try again in a few minutes.")
        if not LIVE:
            store.forget_old(db)
        db.execute(
            "INSERT INTO sessions(token,workspace,created) VALUES(?,?,?)",
            (token, "live" if LIVE else token, time.time()),
        )
        if SAMPLES and not LIVE:
            samples.fill(db, token)
    return jsonify(token=token)


def language(text, label, chosen, last):
    """Answer the way they write. A button is in whatever language the chat was already using."""
    if text.startswith("/"):
        text = label if isinstance(label, str) and not label.startswith("/") else ""
        return (
            last
            if ("hi" if last == "hi" else "en") == ("hi" if re.search(r"[\u0900-\u097F]", text) else "en") or not text
            else "hi"
            if re.search(r"[\u0900-\u097F]", text)
            else "en"
        )
    return booking.tongue(text, "hi" if chosen == "hi" and last == "en" else last)


def converse(token, text, label=None, lang=None, address=None, wait=0.5):
    """One message in, the receptionist's replies out. Used by the website, Telegram and WhatsApp."""
    turn_lock = TURNS[hash(token) % len(TURNS)]
    if not turn_lock.acquire(timeout=wait):  # never let one chat tie up the whole server
        return BUSY
    try:
        with store.connect() as db:
            if not store.allow(db, token, 20, 60):
                return None
        with store.connect() as db:
            session = db.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
            lang = language(text, label, lang, session["lang"])
            turn = assistant.Turn(db, session, text, lang, address=address)
            # A slow AI reply happens in here, before anything is written, so it never holds up other visitors.
            replies = turn.run()
            replies = replies if isinstance(replies, list) else [replies]
            shown = label if text.startswith("/") and isinstance(label, str) and label else text
            store.say(db, token, session["workspace"], "patient", text=shown[:500])
            for reply in replies:
                store.say(db, token, session["workspace"], "desk", **reply)
            db.execute(
                "UPDATE sessions SET state=?, lang=? WHERE token=?",
                (json.dumps(turn.state, ensure_ascii=False), turn.lang, token),
            )
    finally:
        turn_lock.release()
    return replies


ERASE = re.compile(
    r"\W*(?:please |pls )?(?:delete|erase|remove) (?:all )?my data(?: please| pls)?\W*|\W*mera (?:sara )?data (?:delete|hata)\w*(?: \w+){0,2}\W*|\W*मेरा (?:सारा )?डेटा (?:हटा|डिलीट)\w*(?: \w+){0,2}\W*",
    re.I,
)
ERASED = "Done. Your messages, your name and number, and any visits you booked here are deleted."


def erase(token, keep=0):
    """The privacy page promises this. A real clinic has records to keep, so there the message goes to reception like any other."""
    with store.connect() as db:
        store.erase(db, token, keep)


SLOW_DOWN = "That's a lot of messages. Give me a minute to catch up."


@app.post("/api/messages")
def send():
    text = field("text", 500)
    data = request.get_json()
    label = data.get("label")
    if isinstance(label, str):
        label.encode()
    with store.connect() as db:
        token = session_for(db)["token"]
    if ERASE.fullmatch(text) and not LIVE:
        with (
            store.connect() as db
        ):  # the answer is written first: the page only shows messages newer than the last one it has
            place = db.execute("SELECT workspace FROM sessions WHERE token=?", (token,)).fetchone()["workspace"]
            answer = store.say(db, token, place, "desk", text=ERASED)
        erase(token, answer)
        return jsonify(ok=True)
    replies = converse(token, text, label, "hi" if data.get("lang") == "hi" else "en", visitor())
    if replies is BUSY or replies is None:
        abort(429, "Still answering your last message." if replies is BUSY else SLOW_DOWN)
    return jsonify(ok=True)


def later(who, work, *args):
    LANES[hash(who) % len(LANES)].submit(work, *args)


def answer_phone(message_id):
    """Answers one stored message from Telegram or WhatsApp. If the server stops halfway, it is picked up again at the next start."""
    try:
        with store.connect() as db:
            row = db.execute("SELECT job FROM inbox WHERE id=? AND done=0", (message_id,)).fetchone()
            if not row:
                return
            via, who, text, label = json.loads(row["job"])
            token, now = f"{via}:{who}", time.time()
            db.execute(
                "INSERT OR IGNORE INTO sessions(token,workspace,created) VALUES(?,?,?)",
                (token, "live" if LIVE else token, now),
            )
            db.execute(
                "UPDATE sessions SET created=? WHERE token=?", (now, token)
            )  # an active phone chat is never tidied away
            code = re.fullmatch(r"(?:/start|join)? ?([0-9a-f]{24})", text)
            if code:
                join(db, code[1], token)
            if code or text.startswith("/start"):
                text, label = "hello", None
            allowed = bool(text) or store.allow(db, token, 20, 60)
        deliver = telegram.deliver if via == "tg" else whatsapp.deliver
        if ERASE.fullmatch(text or "") and not LIVE:
            erase(token)
            deliver(who, [{"text": ERASED}])
        elif text:
            replies = converse(token, text, label, wait=30)
            if replies is BUSY:
                return
            deliver(who, replies or [{"text": SLOW_DOWN}])
        elif allowed:
            deliver(who, [{"text": "I can only read text messages here. Please type your question."}])
        with store.connect() as db:
            db.execute("UPDATE inbox SET done=1 WHERE id=?", (message_id,))
    except Exception:
        app.logger.exception("A phone message could not be answered")


@app.get("/hooks/whatsapp")
def whatsapp_check():
    """Meta calls this once, when the address is saved in its dashboard."""
    given = request.args.get("hub.verify_token", "")
    if not whatsapp.enabled() or not secrets.compare_digest(given.encode(), whatsapp.setting("VERIFY_TOKEN").encode()):
        abort(404)
    return request.args.get("hub.challenge", "")[:200], 200, {"Content-Type": "text/plain"}


@app.post("/hooks/whatsapp")
def from_whatsapp():
    if not whatsapp.enabled() or not whatsapp.genuine(request.get_data(), request.headers.get("X-Hub-Signature-256")):
        abort(404)
    update = request.get_json(silent=True)
    update = update if isinstance(update, dict) else {}
    whatsapp.note(update)
    for message_id, sender, text, label in whatsapp.read(update):
        with store.connect() as db:
            new = store.accept(db, message_id, ["wa", sender, text, label])
        if new:
            later(sender, answer_phone, message_id)
    return "", 200


def join(db, code, token):
    """Joins a phone to the demo screen its owner has open."""
    link = db.execute("SELECT workspace FROM links WHERE code=?", (code,)).fetchone()
    if link and not LIVE:
        db.execute(
            "UPDATE sessions SET workspace=?, state='{}', created=? WHERE token=?",
            (link["workspace"], time.time(), token),
        )
    return bool(link) and not LIVE


@app.post("/hooks/telegram")
def from_telegram():
    given = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not telegram.token() or not secrets.compare_digest(given.encode(), telegram.secret().encode()):
        abort(404)
    update = request.get_json(silent=True)
    if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
        abort(400)
    message = telegram.read(update)
    if message:
        chat, text, label = message
        with store.connect() as db:
            new = store.accept(db, update["update_id"], ["tg", chat, text, label])
        if new:
            later(chat, answer_phone, str(update["update_id"]))
    return "", 204


@app.get("/api/phone")
def phone_links():
    """Links that open the same chat on a phone and join it to this visitor's demo."""
    number, bot = whatsapp.setting("NUMBER") if whatsapp.enabled() else "", telegram.username
    code = ""
    with store.connect() as db:
        place = session_for(db)["workspace"]
        if (number or bot) and not LIVE:
            db.execute("INSERT OR IGNORE INTO links VALUES(?,?)", (secrets.token_hex(12), place))
            code = db.execute("SELECT code FROM links WHERE workspace=?", (place,)).fetchone()["code"]
    return jsonify(
        telegram=f"https://t.me/{bot}" + (f"?start={code}" if code else "") if bot else None,
        # Meta's free test numbers answer only people on the owner's list, so the page doesn't offer one to strangers.
        listed_only=number.startswith("1555"),
        whatsapp=f"https://wa.me/{number}?text=" + (f"join%20{code}" if code else "Hello") if number else None,
    )


@app.get("/api/messages")
def read():
    after = request.args.get("after", 0, type=int)
    with store.connect() as db:
        session = session_for(db)
        rows = db.execute(
            "SELECT * FROM messages WHERE session=? AND id>? ORDER BY id", (session["token"], after)
        ).fetchall()
    return jsonify(messages=[{"id": r["id"], "role": r["role"], **json.loads(r["body"])} for r in rows])


@app.get("/api/desk")
def desk():
    with store.connect() as db:
        place = owner_workspace(db)
        today = booking.now().date()
        # The screen asks every few seconds. Usually nothing changed, and this one line says so.
        rev = (
            "-".join(
                str(v)
                for v in db.execute(
                    """SELECT (SELECT max(id) FROM messages WHERE workspace=:w),
            (SELECT count(*) || '.' || coalesce(sum(asked + urgent * 2), 0) || '.' || count(phone) || '.' || coalesce(sum(length(question)), 0) FROM gaps WHERE workspace=:w), (SELECT count(answer) FROM gaps WHERE workspace=:w),
            (SELECT count(*) || '.' || coalesce(max(changed), 0) FROM appointments WHERE workspace=:w)""",
                    {"w": place},
                ).fetchone()
            )
            + f"-{today}"
        )
        if request.args.get("rev") == rev:
            return jsonify(rev=rev, same=True)
        visits = db.execute(
            "SELECT * FROM appointments WHERE workspace=? AND status IN ('booked','blocked') AND day>=? ORDER BY day,hour",
            (place, str(today)),
        ).fetchall()
        gaps = db.execute(
            """SELECT *, (SELECT name FROM appointments WHERE session=gaps.session AND name!='' ORDER BY id DESC LIMIT 1) AS who FROM gaps WHERE workspace=:w AND (answer IS NULL OR id IN (SELECT id FROM gaps WHERE workspace=:w AND answer IS NOT NULL
            ORDER BY id DESC LIMIT 30)) ORDER BY answer IS NOT NULL, urgent DESC, asked DESC, id DESC LIMIT 500""",
            {"w": place},
        ).fetchall()
        chats = db.execute(
            """SELECT s.rowid AS id, count(*) AS size, max(m.created) AS at, substr(s.token,1,3) AS via,
            (SELECT body FROM messages WHERE session=s.token AND role='patient' ORDER BY id LIMIT 1) AS first,
            (SELECT name FROM appointments WHERE session=s.token AND name!='' ORDER BY id DESC LIMIT 1) AS who
            FROM sessions s JOIN messages m ON m.session=s.token WHERE s.workspace=? AND m.workspace=? GROUP BY s.token ORDER BY at DESC LIMIT 50""",
            (place, place),
        ).fetchall()
    days = [today + booking.timedelta(n) for n in range(91)]  # reception books the next braces visit months ahead
    return jsonify(
        rev=rev,
        days=[
            {
                "day": str(d),
                "label": booking.show_day(d, "en"),
                "open": [booking.hours(d).start, booking.hours(d).stop],
                "in": [k for k in booking.DENTISTS if booking.works(k, d) and booking.hours(d)],
            }
            for d in days
        ],
        dentists=[{"id": k, "name": d["en"]} for k, d in booking.DENTISTS.items()],
        services=[{"id": k, "name": booking.service_name(k)} for k in (*booking.SERVICES, *booking.AT_THE_DESK)],
        now=booking.now().hour,
        visits=[
            {
                "id": v["id"],
                "name": v["name"],
                "phone": v["phone"],
                "service": booking.service_name(v["service"]),
                "reason": v["reason"] or "",
                "about": v["service"],
                "day": v["day"],
                "hour": v["hour"],
                "label": f"{booking.show_day(v['day'], 'en')} at {booking.show_time(v['hour'], 'en')}",
                "dentist": v["dentist"],
                "blocked": v["status"] == "blocked",
                "source": SOURCES.get(v["session"], "chat"),
                "confirmed": bool(v["confirmed"]),
                "reminded": bool(v["reminded"]),
            }
            for v in visits
        ],
        gaps=[
            {
                k: g[k]
                for k in ("id", "question", "lang", "phone", "answer", "asked", "private", "created", "urgent", "who")
            }
            for g in gaps
        ],
        chats=[
            {
                "id": c["id"],
                "size": c["size"],
                "at": c["at"],
                "via": {"tg:": "Telegram", "wa:": "WhatsApp"}.get(c["via"], ""),
                "who": c["who"],
                "first": json.loads(c["first"])["text"] if c["first"] else "",
            }
            for c in chats
        ],
    )


@app.get("/api/chats/<int:number>")
def chat_log(number):
    with store.connect() as db:
        place = owner_workspace(db)
        rows = db.execute(
            """SELECT m.* FROM messages m JOIN sessions s ON s.token=m.session WHERE s.rowid=? AND m.workspace=? ORDER BY m.id LIMIT 300""",
            (number, place),
        ).fetchall()
    out = []
    for r in rows:
        body = json.loads(r["body"])
        out.append(
            {
                "role": r["role"],
                "at": r["created"],
                "text": body["text"],
                "source": (body.get("source") or {}).get("title"),
            }
        )
    return jsonify(messages=out) if out else abort(404, "Chat not found.")


@app.get("/api/knowledge")
def knowledge():
    with store.connect() as db:
        place = owner_workspace(db)
        edits = {
            (r["lang"], r["section"]): r["body"] for r in db.execute("SELECT * FROM edits WHERE workspace=?", (place,))
        }
        now = {lang: assistant.wording(lang, edits) for lang in assistant.DOCUMENTS}
        taught = db.execute(
            "SELECT id, question, answer, lang FROM taught WHERE workspace=? ORDER BY id DESC", (place,)
        ).fetchall()
    return jsonify(
        sections=[
            {
                "id": s.id,
                "title": s.title,
                "lang": lang,
                "text": now[lang][s.id],
                "changed": now[lang][s.id] != s.body,
                "locked": s.id in LOCKED,
            }
            for lang, group in assistant.DOCUMENTS.items()
            for s in group
        ],
        taught=[dict(t) for t in taught],
    )


TONGUES = {"en": "English", "hi": "Hindi", "hl": "Hinglish"}
LOCKED = ("hours", "holidays")  # these must always agree with the diary


@app.delete("/api/taught/<int:number>")
def unteach(number):
    with store.connect() as db:
        done = db.execute("DELETE FROM taught WHERE id=? AND workspace=?", (number, owner_workspace(db))).rowcount
    return jsonify(ok=True) if done else abort(404, "Answer not found.")


@app.put("/api/knowledge/<lang>/<section>")
def edit(lang, section):
    """The clinic changes its own wording or prices. The next answer uses it."""
    text = field("text", 600)
    if lang not in assistant.DOCUMENTS or section not in {s.id for s in assistant.DOCUMENTS[lang]}:
        abort(404, "That page doesn't exist.")
    if section in LOCKED:
        abort(400, "This also sets which times can be booked, so it is changed in the settings.")
    with store.connect() as db:
        saved = spread(db, owner_workspace(db), lang, section, text)
    return jsonify(
        ok=True,
        also=[f"{title} ({TONGUES[other]})" for other, name, title in saved if (other, name) != (lang, section)],
    )


PRICE = re.compile(r"₹\d+(?:,\d+)*")


def pages(db, place):
    """The clinic's pages as patients get them now: {(language, page): (title, text)}."""
    edits = {
        (r["lang"], r["section"]): r["body"] for r in db.execute("SELECT * FROM edits WHERE workspace=?", (place,))
    }
    return {
        (lang, s.id): (s.title, assistant.wording(lang, edits)[s.id])
        for lang, group in assistant.DOCUMENTS.items()
        for s in group
    }


def spread(db, place, lang, section, text):
    """Saves a page. If a price changed on it, the same price changes in the other language and in the price list too."""
    now = pages(db, place)
    changed = {(lang, section): text}
    was, new = PRICE.findall(now[lang, section][1]), PRICE.findall(text)
    for old, fresh in zip(was, new, strict=True) if len(was) == len(new) else ():
        # Which treatment does the old price belong to? If two share a price, a person has to say which one changed.
        owners = {name for (_, name), (_, body) in now.items() if name != "prices" and old in PRICE.findall(body)}
        if old != fresh and len(owners) == 1 and section in owners | {"prices"}:
            for key, (_, body) in now.items():
                if key != (lang, section) and key[1] in owners | {"prices"}:
                    changed[key] = PRICE.sub(lambda m, a=old, b=fresh: b if m[0] == a else m[0], changed.get(key, body))
    changed = {key: body for key, body in changed.items() if body != now[key][1] or key == (lang, section)}
    if lang == "en" and ("hl", section) not in changed:
        db.execute(
            "DELETE FROM edits WHERE workspace=? AND lang='hl' AND section=?", (place, section)
        )  # the Hinglish page follows this one
    for (one, name), body in changed.items():
        db.execute(
            """INSERT INTO edits(workspace,lang,section,body) VALUES(?,?,?,?)
                      ON CONFLICT(workspace,lang,section) DO UPDATE SET body=excluded.body""",
            (place, one, name, body),
        )
    return [(one, name, now[one, name][0]) for one, name in changed]


@app.get("/api/prices")
def prices():
    """The website's price table, so it always says the same as the chat."""
    with store.connect() as db:
        place = "live" if LIVE else session_for(db)["workspace"]
        return jsonify(
            {
                name: PRICE.findall(body)
                for (lang, name), (_, body) in pages(db, place).items()
                if lang == "en" and PRICE.search(body)
            }
        )


@app.post("/api/gaps/<int:gap_id>/answer")
def teach(gap_id):
    """The clinic answers a patient. If they tick the box, the chat gives everyone the same answer from now on."""
    answer, share = field("answer", 600), request.get_json().get("share") is True
    with store.connect() as db:
        workspace = owner_workspace(db)
        gap = db.execute("SELECT * FROM gaps WHERE id=? AND workspace=?", (gap_id, workspace)).fetchone() or abort(
            404, "Question not found."
        )
        if gap["answer"]:
            abort(400, "This question already has an answer.")
        if not db.execute("UPDATE gaps SET answer=? WHERE id=? AND answer IS NULL", (answer, gap_id)).rowcount:
            abort(400, "This question already has an answer.")
        # Medical questions get a personal reply, but never become a standard answer for everyone.
        db.execute(
            "UPDATE sessions SET state=json_remove(state,'$.gap') WHERE token=? AND json_extract(state,'$.step') IS NULL",
            (gap["session"],),
        )
        if share and not gap["private"] and not assistant.safety.check(gap["question"]):
            db.execute(
                "INSERT INTO taught(workspace,lang,question,answer) VALUES(?,?,?,?)",
                (workspace, "hi" if gap["lang"] == "hi" else "en", gap["question"], answer),
            )
        reply = assistant.T[gap["lang"]]["team"].format(answer=answer)
        store.say(db, gap["session"], workspace, "desk", kind="team", chips=[], text=reply)
        db.execute(
            "UPDATE sessions SET state=json_set(json_remove(state,'$.offer','$.cancelling'),'$.spoke',1) WHERE token=?",
            (gap["session"],),
        )
    via, _, who = gap["session"].partition(":")
    arrived = (
        telegram.deliver(int(who), [{"text": reply}])
        if via == "tg"
        else whatsapp.deliver(who, [{"text": reply}])
        if via == "wa"
        else True
    )
    return jsonify(ok=True, arrived=arrived)


SOURCES = {"sample": "sample", "desk": "desk"}  # everything else came from a chat


def tell(session, key, visit=None, chips=(), kind="team", **values):
    """Writes to a patient's chat first, for a reminder or a change by the clinic. Returns False if it can't reach them."""
    if session in SOURCES:
        return False
    with store.connect() as db:
        chat = db.execute("SELECT * FROM sessions WHERE token=?", (session,)).fetchone()
        if not chat:
            return False
        lines = assistant.T[chat["lang"]]
        if visit:
            service = (
                lines["with"].format(
                    service=booking.service_name(visit["service"], chat["lang"]),
                    dentist=booking.DENTISTS[visit["dentist"]][chat["lang"]],
                )
                if visit["dentist"] in booking.DENTISTS
                else booking.service_name(visit["service"], chat["lang"])
            )
            values.update(
                service=service,
                day=booking.show_day(visit["day"], chat["lang"]),
                time=booking.show_time(visit["hour"], chat["lang"]),
            )
        reply = {
            "text": lines[key].format(**{"phone": booking.PHONE_SHOWN, **values}),
            "chips": [{"label": lines[name], "send": send} for name, send in chips],
            "kind": kind,
        }
        store.say(db, session, chat["workspace"], "desk", **reply)
        # Whatever the chat asked before this, a "yes" now answers this message and nothing else.
        state = {k: v for k, v in json.loads(chat["state"]).items() if k not in ("offer", "cancelling")}
        if key in ("clinic_moved", "clinic_cancelled"):  # a change they had half asked for is out of date now
            state = {
                k: v
                for k, v in state.items()
                if k not in ("moving", "old", "step", "day", "hour", "service", "dentist")
            }
        state.update(
            {"spoke": 1},
            **(
                {"offer": f"/coming {visit['id']}"}
                if key == "remind"
                else {"offer": "/book"}
                if key == "clinic_cancelled"
                else {"offer": f"/moved {visit['id']}"}
                if key == "clinic_moved"
                else {}
            ),
        )
        db.execute("UPDATE sessions SET state=? WHERE token=?", (json.dumps(state, ensure_ascii=False), session))
    via, _, who = session.partition(":")
    return (
        telegram.deliver(int(who), [reply]) if via == "tg" else whatsapp.deliver(who, [reply]) if via == "wa" else True
    )


def on_web(visit):
    """Booked on the website: they only see a message there if they still have the chat open, so somebody should phone."""
    return visit["session"] not in SOURCES and ":" not in visit["session"]


def slot(data):
    """A place in the diary, checked: (day, hour, dentist)."""
    day, hour, dentist = data.get("day"), data.get("hour"), str(data.get("dentist"))
    try:
        day = booking.date.fromisoformat(day) if isinstance(day, str) else None
    except ValueError:
        day = None
    today = booking.now().date()
    if (
        not day
        or not today <= day <= today + booking.timedelta(90)
        or type(hour) is not int
        or hour not in booking.hours(day)
    ):
        abort(400, "The clinic isn't open then.")
    if dentist not in booking.DENTISTS or not booking.works(dentist, day):
        abort(400, "That dentist isn't in on that day.")
    return str(day), hour, dentist


def posted():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else abort(400, "Send a JSON object.")


def a_visit(db, visit_id, status="booked"):
    if not store.allow(db, f"desk:{owner_workspace(db)}", 60, 60):
        abort(429, "That's a lot of changes. Wait a minute.")
    return db.execute(
        "SELECT * FROM appointments WHERE id=? AND workspace=? AND status=?", (visit_id, owner_workspace(db), status)
    ).fetchone() or abort(404, "Appointment not found.")


@app.post("/api/visits")
def add_visit():
    """Reception writes in somebody who phoned or walked in, or blocks a time. The chat stops offering it at once."""
    data = posted()
    blocked = data.get("block") is True
    if blocked and data.get("all_day") is True:
        return block_day(data)
    name, phone, service = data.get("name"), data.get("phone"), str(data.get("service"))
    name = " ".join(name.split())[:60] if isinstance(name, str) else ""
    if not blocked and (not name or not booking.service_name(service)):
        abort(400, "Fill in a name and what the visit is for.")
    phone = phone.strip()[:20] if isinstance(phone, str) else ""
    if phone and not re.fullmatch(r"[+\d][\d ()-]{5,19}", phone, re.ASCII):
        abort(400, "That phone number doesn't look right.")
    name.encode()
    with store.connect() as db:
        place, (day, hour, dentist), now = owner_workspace(db), slot(data), time.time()
        if not store.allow(db, f"desk:{place}", 60, 60):
            abort(429, "That's a lot of changes. Wait a minute.")
        try:
            db.execute(
                "INSERT INTO appointments(session,workspace,service,day,hour,dentist,name,phone,status,created,changed) VALUES('desk',?,?,?,?,?,?,?,?,?,?)",
                (
                    place,
                    None if blocked else service,
                    day,
                    hour,
                    dentist,
                    name or "Blocked",
                    phone,
                    "blocked" if blocked else "booked",
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError:
            abort(409, "That time was just taken.")
    return jsonify(ok=True), 201


def block_day(data):
    """A dentist is away: every free hour of that day is taken out. Visits already booked stay, and reception is told how many."""
    name = " ".join(str(data.get("name") or "Away").split())[:60] or "Away"
    name.encode()
    with store.connect() as db:
        place, (day, _, dentist), now = owner_workspace(db), slot(data), time.time()
        if not store.allow(db, f"desk:{place}", 60, 60):
            abort(429, "That's a lot of changes. Wait a minute.")
        left = 0
        db.execute("INSERT OR REPLACE INTO away VALUES(?,?,?,?)", (place, day, dentist, name))
        for hour in booking.open_slots(booking.date.fromisoformat(day), ()):
            try:
                db.execute(
                    "INSERT INTO appointments(session,workspace,service,day,hour,dentist,name,phone,status,created,changed) VALUES('desk',?,NULL,?,?,?,?,'','blocked',?,?)",
                    (place, day, hour, dentist, name, now, now),
                )
            except sqlite3.IntegrityError:
                left += db.execute(
                    "SELECT count(*) FROM appointments WHERE workspace=? AND day=? AND hour=? AND dentist=? AND status='booked'",
                    (place, day, hour, dentist),
                ).fetchone()[0]
    return jsonify(ok=True, left=left), 201


@app.put("/api/visits/<int:visit_id>")
def move_visit(visit_id):
    """Reception moves a visit. A patient who booked by chat is told there."""
    data = posted()
    with store.connect() as db:
        visit, (day, hour, dentist) = a_visit(db, visit_id), slot(data)
        try:
            db.execute(
                "UPDATE appointments SET day=?, hour=?, dentist=?, changed=?, reminded=NULL, confirmed=0 WHERE id=?",
                (day, hour, dentist, time.time(), visit_id),
            )
        except sqlite3.IntegrityError:
            abort(409, "That time was just taken.")
        store.keep_days_off(db, visit["workspace"])
    told = tell(
        visit["session"],
        "clinic_moved",
        {**dict(visit), "day": day, "hour": hour, "dentist": dentist},
        [("cancel_it", f"/drop {visit_id}"), ("move_it", f"/move {visit_id}")],
    )
    return jsonify(ok=True, told=told, web=on_web(visit))


@app.delete("/api/visits/<int:visit_id>")
def cancel(visit_id):
    with store.connect() as db:
        place = owner_workspace(db)
        if not store.allow(db, f"desk:{place}", 60, 60):
            abort(429, "That's a lot of changes. Wait a minute.")
        visit = db.execute(
            "SELECT * FROM appointments WHERE id=? AND workspace=? AND status IN ('booked','blocked')",
            (visit_id, place),
        ).fetchone() or abort(404, "Appointment not found.")
        db.execute("UPDATE appointments SET status='cancelled', changed=? WHERE id=?", (time.time(), visit_id))
        if visit["status"] == "blocked":  # opened by hand, so the day off is over
            db.execute(
                "DELETE FROM away WHERE workspace=? AND day=? AND dentist=?", (place, visit["day"], visit["dentist"])
            )
        store.keep_days_off(db, place)
        if visit["status"] == "blocked" and request.args.get("all") == "1":  # back from leave
            db.execute(
                "UPDATE appointments SET status='cancelled', changed=? WHERE workspace=? AND day=? AND dentist=? AND status='blocked'",
                (time.time(), place, visit["day"], visit["dentist"]),
            )
    told = visit["status"] == "booked" and tell(visit["session"], "clinic_cancelled", visit, [("book", "/book")])
    return jsonify(ok=True, told=told, web=on_web(visit))


def remind(visit):
    """Asks a patient whether they are coming. Marked first, so nobody is ever reminded twice."""
    with store.connect() as db:
        if not db.execute(
            "UPDATE appointments SET reminded=?, changed=? WHERE id=? AND status='booked' AND reminded IS NULL",
            (time.time(), time.time(), visit["id"]),
        ).rowcount:
            return False
    return tell(
        visit["session"],
        "remind",
        visit,
        [
            ("coming", f"/coming {visit['id']}"),
            ("move_it", f"/move {visit['id']}"),
            ("cancel_it", f"/drop {visit['id']}"),
        ],
    )


@app.post("/api/visits/<int:visit_id>/remind")
def remind_now(visit_id):
    with store.connect() as db:
        visit = a_visit(db, visit_id)
    if visit["session"] in SOURCES:
        abort(400, "This visit wasn't booked by chat, so please call them.")
    if visit["reminded"]:
        abort(400, "They have already had a reminder.")
    return jsonify(ok=True, told=remind(visit))


def remind_due():
    """Everybody coming in the next 24 hours, unless they only just booked."""
    now = booking.now()
    ahead = now + booking.timedelta(hours=24)
    with store.connect() as db:
        due = db.execute(
            """SELECT * FROM appointments WHERE status='booked' AND reminded IS NULL AND session NOT IN ('sample','desk') AND coalesce(changed, created)<?
            AND (day>? OR day=? AND hour>?) AND (day<? OR day=? AND hour<=?) LIMIT 50""",
            (
                time.time() - 3 * 3600,
                str(now.date()),
                str(now.date()),
                now.hour,
                str(ahead.date()),
                str(ahead.date()),
                ahead.hour,
            ),
        ).fetchall()
    for visit in due if 9 <= now.hour < 20 else ():  # nobody wants a message at night
        remind(visit)


def reminders():
    while True:
        try:
            remind_due()
        except Exception:  # try again at the next round
            app.logger.exception("Reminders had a problem")
        time.sleep(60)


@app.post("/api/gaps/<int:gap_id>/done")
def handled(gap_id):
    """Reception has dealt with it by phone, so there is nothing to write."""
    with store.connect() as db:
        done = db.execute(
            "UPDATE gaps SET answer='', urgent=0 WHERE id=? AND workspace=? AND answer IS NULL",
            (gap_id, owner_workspace(db)),
        ).rowcount
    return jsonify(ok=True) if done else abort(404, "Question not found.")


def catch_up():
    """Phone messages that arrived just before a restart still get their answer."""
    with store.connect() as db:
        waiting = [
            (r["id"], json.loads(r["job"])[1])
            for r in db.execute("SELECT * FROM inbox WHERE done=0 AND at>? ORDER BY at", (time.time() - 3600,))
        ]
    for message_id, who in waiting:
        later(who, answer_phone, message_id)


catch_up()
if os.environ.get("REMINDERS", "1") == "1":
    threading.Thread(target=reminders, daemon=True).start()

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
