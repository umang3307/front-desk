"""Decides what the receptionist says next.

Order matters: safety rules, then an unfinished booking, then the documents.
"""
import json
import sqlite3
import time
from pathlib import Path

import booking
import llm
import safety
from knowledge import Knowledge, Section, load

HERE = Path(__file__).parent
DOCUMENTS = {lang: load(HERE / "kb" / lang) for lang in ("en", "hi")}
CONFIDENT = 0.55  # share of the question that must be covered by a section to answer without AI
CLOSE = 0.3       # below CONFIDENT but above this, offer the topic as a button instead of answering

T = {
    "en": {
        "emergency": "This could be an emergency. Please call 112 or go to the nearest hospital now. Don't wait for a reply here.",
        "medical": "I can't give medical advice, because only a dentist who has seen you can do that safely. I can book you a check-up, or pass your question to the team.",
        "unknown": "I don't have that in the clinic's information, so I won't guess. I can ask the team for you.",
        "close": "I'm not certain I have that, so I won't guess. Is it one of these, or shall I ask the team?",
        "hello": "Hello! I can answer questions about Marigold Dental or book you a visit. What do you need?",
        "thanks": "You're welcome! Is there anything else you'd like to know?",
        "service": "Happy to. What is the visit for?",
        "day": "Which day suits you?",
        "day_again": "I can't book that day. Here are the next days with free times.",
        "time": "These times are free on {day}. Which one?",
        "time_again": "That time isn't free on {day}. These are:",
        "name": "{day} at {time}. What name should I put it under?",
        "name_again": "Please type just the patient's name.",
        "phone": "Thanks, {name}. What mobile number can the clinic reach you on?",
        "phone_again": "That doesn't look like an Indian mobile number. It should have 10 digits and start with 6, 7, 8 or 9.",
        "confirm": "Please check this:\n{service}\n{day} at {time}\n{name}, {phone}\n\nShall I book it?",
        "booked": "You're booked: {service} on {day} at {time}. You can change or cancel free of charge up to 4 hours before.",
        "taken": "Someone just took that time. These are still free on {day}:",
        "stopped": "No problem, I've stopped the booking. Nothing was saved.",
        "ask_phone": "Sure. What mobile number should the team reply to?",
        "asked": "Done. I've sent your question to the team with your number. Their answer will also appear here.",
        "back": "Back to your booking. ",
        "team": "The clinic replied: {answer}",
        "book": "Book a visit", "ask": "Ask the team", "yes": "Yes, book it", "stop": "Stop",
    },
    "hi": {
        "emergency": "यह इमरजेंसी हो सकती है। कृपया अभी 112 पर कॉल करें या नज़दीकी अस्पताल जाएँ। यहाँ जवाब का इंतज़ार न करें।",
        "medical": "मैं इलाज की सलाह नहीं दे सकता, क्योंकि यह वही डेंटिस्ट सुरक्षित रूप से दे सकते हैं जिन्होंने आपको देखा हो। मैं जाँच बुक कर सकता हूँ या आपका सवाल टीम को भेज सकता हूँ।",
        "unknown": "यह बात क्लिनिक की जानकारी में नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। मैं आपके लिए टीम से पूछ सकता हूँ।",
        "close": "मुझे पक्का नहीं पता, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। क्या आप इनमें से कुछ पूछ रहे हैं, या मैं टीम से पूछूँ?",
        "hello": "नमस्ते! मैं मैरीगोल्ड डेंटल के बारे में सवालों के जवाब दे सकता हूँ या आपकी विज़िट बुक कर सकता हूँ। आपको क्या चाहिए?",
        "thanks": "आपका स्वागत है! क्या आप कुछ और जानना चाहेंगे?",
        "service": "ज़रूर। आप किसलिए आना चाहते हैं?",
        "day": "आपके लिए कौन सा दिन ठीक रहेगा?",
        "day_again": "उस दिन बुकिंग नहीं हो सकती। इन दिनों में समय खाली है।",
        "time": "{day} को ये समय खाली हैं। कौन सा ठीक है?",
        "time_again": "{day} को वह समय खाली नहीं है। ये समय खाली हैं:",
        "name": "{day}, {time}। बुकिंग किस नाम से करूँ?",
        "name_again": "कृपया सिर्फ़ मरीज़ का नाम लिखें।",
        "phone": "धन्यवाद, {name}। क्लिनिक आपसे किस मोबाइल नंबर पर बात कर सकता है?",
        "phone_again": "यह भारतीय मोबाइल नंबर नहीं लगता। इसमें 10 अंक होने चाहिए और यह 6, 7, 8 या 9 से शुरू होना चाहिए।",
        "confirm": "कृपया जाँच लें:\n{service}\n{day}, {time}\n{name}, {phone}\n\nक्या मैं इसे बुक कर दूँ?",
        "booked": "आपकी बुकिंग हो गई: {service}, {day}, {time}। आप 4 घंटे पहले तक इसे मुफ़्त में बदल या रद्द कर सकते हैं।",
        "taken": "वह समय अभी किसी और ने ले लिया। {day} को ये समय अभी भी खाली हैं:",
        "stopped": "कोई बात नहीं, मैंने बुकिंग रोक दी है। कुछ भी सेव नहीं हुआ।",
        "ask_phone": "ज़रूर। टीम किस मोबाइल नंबर पर जवाब दे?",
        "asked": "हो गया। मैंने आपका सवाल और नंबर टीम को भेज दिया है। उनका जवाब यहाँ भी दिखेगा।",
        "back": "अब आपकी बुकिंग पर वापस। ",
        "team": "क्लिनिक का जवाब: {answer}",
        "book": "विज़िट बुक करें", "ask": "टीम से पूछें", "yes": "हाँ, बुक करें", "stop": "रोकें",
    },
}


def chip(label, action=None):
    return {"label": label, "send": action or label}


class Turn:
    """One patient message and everything needed to answer it."""

    def __init__(self, db, session, text, lang):
        self.db, self.token, self.workspace = db, session["token"], session["workspace"]
        self.state, self.text, self.lang = json.loads(session["state"]), text, lang
        self.t = T[lang]
        self.close = []

    def reply(self, key, chips=(), kind="plain", **values):
        return {"text": self.t[key].format(**values), "chips": list(chips), "kind": kind}

    # -- documents ---------------------------------------------------------

    def knowledge(self):
        rows = self.db.execute("SELECT * FROM taught WHERE workspace=? AND lang=?", (self.workspace, self.lang))
        source = "क्लिनिक टीम" if self.lang == "hi" else "Clinic team"
        taught = [Section(f"team-{r['id']}", r["question"], r["answer"], r["question"], source) for r in rows]
        return Knowledge([Section(s.id, s.title, s.body, s.aliases, s.source) for s in DOCUMENTS[self.lang]] + taught)

    def look_up(self):
        matches = self.knowledge().search(self.text)
        self.close = [m.section for m in matches if CLOSE <= m.coverage < CONFIDENT][:2]
        section, text = None, ""
        status = "failed"
        if matches and llm.enabled():
            status, text, ids = llm.answer(self.text, [m.section for m in matches], self.lang)
            if status == "ok":
                section = next(m.section for m in matches if m.section.id == ids[0])
        if status == "failed" and matches and matches[0].coverage >= CONFIDENT:
            section = matches[0].section
            text = section.body
        return self.quote(section, text) if section else None

    @staticmethod
    def quote(section, text):
        return {"text": text, "kind": "answer", "chips": [],
                "source": {"title": section.title, "file": section.source, "text": section.body}}

    def unknown(self, key="unknown"):
        gap = self.db.execute("INSERT INTO gaps(session,workspace,question,lang,created) VALUES(?,?,?,?,?)",
                              (self.token, self.workspace, self.text, self.lang, time.time())).lastrowid
        self.state["gap"] = gap
        chips = [chip(self.t["ask"], "/ask"), chip(self.t["book"], "/book")]
        if key == "unknown" and self.close:
            return self.reply("close", [chip(s.title, f"/topic {s.id}") for s in self.close] + chips[:1], "careful")
        return self.reply(key, chips, "careful")

    # -- booking -----------------------------------------------------------

    def taken(self, day):
        rows = self.db.execute("SELECT hour FROM appointments WHERE workspace=? AND day=? AND status='booked'",
                               (self.workspace, str(day)))
        return {r["hour"] for r in rows}

    def slots(self, day):
        return booking.open_slots(day, self.taken(day))

    def days(self):
        today = booking.now().date()
        return [d for d in (today + booking.timedelta(n) for n in range(14)) if self.slots(d)]

    def day_chips(self):
        return [chip(booking.show_day(d, self.lang), f"/day {d}") for d in self.days()[:5]]

    def time_chips(self, day):
        return [chip(booking.show_time(h, self.lang), f"/time {h}") for h in self.slots(day)]

    def shown(self):
        s = self.state
        out = {"name": s.get("name"), "phone": s.get("phone")}
        if s.get("service"):
            out["service"] = booking.SERVICES[s["service"]][self.lang]
        if s.get("day"):
            out["day"] = booking.show_day(s["day"], self.lang)
        if "hour" in s:
            out["time"] = booking.show_time(s["hour"], self.lang)
        return out

    def prompt(self, step, key=None, prefix=""):
        """Ask for the next missing detail."""
        self.state["step"] = step
        chips = []
        if step == "service":
            chips = [chip(s[self.lang], f"/service {k}") for k, s in booking.SERVICES.items()]
        elif step == "day":
            chips = self.day_chips()
        elif step == "time":
            chips = self.time_chips(booking.date.fromisoformat(self.state["day"]))
        elif step == "confirm":
            chips = [chip(self.t["yes"], "/yes")]
        out = self.reply(key or step, chips + [chip(self.t["stop"], "/stop")], "booking", **self.shown())
        out["text"] = prefix + out["text"]
        return out

    def start_booking(self):
        gap = self.state.get("gap")
        self.state = {"gap": gap} if gap else {}
        service = booking.find_service(self.text)
        if not service:
            return self.prompt("service")
        self.state["service"] = service
        return self.after_service()

    def after_service(self):
        day = booking.find_day(self.text, self.days())
        if not day:
            return self.prompt("day")
        self.state["day"] = str(day)
        hour = booking.find_hour(self.text, self.slots(day))
        if hour is None:
            return self.prompt("time")
        self.state["hour"] = hour
        return self.prompt("name")

    def booking_step(self):
        """Returns a reply, or None if the message wasn't an answer to the booking question."""
        step, text = self.state["step"], self.text
        command, _, value = text.partition(" ") if text.startswith("/") else ("", "", "")
        if command == "/stop" or booking.STOP.search(text):
            self.state = {}
            return self.reply("stopped", [chip(self.t["book"], "/book")])

        if step == "service":
            service = value if command == "/service" and value in booking.SERVICES else booking.find_service(text)
            if service:
                self.state["service"] = service
                return self.after_service()

        elif step == "day":
            days = self.days()
            day = next((d for d in days if str(d) == value), None) if command == "/day" else booking.find_day(text, days)
            if day:
                self.state["day"] = str(day)
                return self.prompt("time")
            if command == "/day":
                return self.prompt("day", "day_again")

        elif step == "time":
            slots = self.slots(booking.date.fromisoformat(self.state["day"]))
            hour = int(value) if command == "/time" and value.isdigit() else booking.find_hour(text, slots)
            if hour in slots:
                self.state["hour"] = hour
                return self.prompt("name")
            if command == "/time" or any(c.isdigit() for c in text):
                return self.prompt("time", "time_again")

        elif step == "name" and not command:
            if "?" in text:
                return None
            name = booking.find_name(text)
            if not name:
                return self.prompt("name", "name_again")
            self.state["name"] = name
            return self.prompt("phone")

        elif step == "phone" and not command:
            phone = booking.find_phone(text)
            if phone:
                self.state["phone"] = phone
                return self.prompt("confirm")
            if sum(c.isdigit() for c in text) >= 4:
                return self.prompt("phone", "phone_again")

        elif step == "confirm" and (command == "/yes" or booking.YES.search(text)):
            return self.save_booking()
        return None

    def save_booking(self):
        s = self.state
        day = booking.date.fromisoformat(s["day"])
        try:
            if s["hour"] not in self.slots(day):
                raise sqlite3.IntegrityError
            # The unique index makes a double booking impossible even if two people confirm together.
            self.db.execute("INSERT INTO appointments(session,workspace,service,day,hour,name,phone,created) VALUES(?,?,?,?,?,?,?,?)",
                            (self.token, self.workspace, s["service"], s["day"], s["hour"], s["name"], s["phone"], time.time()))
        except sqlite3.IntegrityError:
            s.pop("hour")
            if not self.slots(day):
                return self.prompt("day", "day_again")
            return self.prompt("time", "taken")
        done = self.reply("booked", kind="booked", **self.shown())
        self.state = {}
        return done

    # -- one turn ----------------------------------------------------------

    def run(self):
        text = self.text
        danger = safety.check(text)
        if danger == "emergency":
            self.state = {}
            return self.reply("emergency", kind="emergency")
        if text == "/book":
            self.text = ""
            return self.start_booking()
        if text == "/ask" and self.state.get("gap"):
            self.state["step"] = "ask"
            return self.reply("ask_phone", [chip(self.t["stop"], "/stop")])
        if self.state.get("step") == "ask":
            phone = booking.find_phone(text)
            if phone:
                self.db.execute("UPDATE gaps SET phone=? WHERE id=? AND session=?", (phone, self.state["gap"], self.token))
                self.state = {}
                return self.reply("asked", kind="booked")
            if text == "/stop" or booking.STOP.search(text):
                self.state = {}
                return self.reply("thanks")
            if sum(c.isdigit() for c in text) >= 4:
                return self.reply("phone_again", [chip(self.t["stop"], "/stop")])
            self.state.pop("step")
        if self.state.get("step"):
            answer = None if danger else self.booking_step()
            if answer:
                return answer
            # They asked something else mid-booking: answer it, then pick up where we were.
            step, side = self.state["step"], self.unknown("medical") if danger else self.look_up()
            if side:
                again = self.prompt(step, prefix=self.t["back"])
                return [dict(side, chips=[]), again]
            if "?" in text or step == "confirm":
                side = self.unknown()
                return [dict(side, chips=[]), self.prompt(step, prefix=self.t["back"])]
            return self.prompt(step, "name_again" if step == "name" else "phone_again" if step == "phone" else None)
        if danger == "medical":
            return self.unknown("medical")
        if text.startswith("/topic "):
            section = next((s for s in self.knowledge().sections if s.id == text[7:]), None)
            if section:
                return self.quote(section, section.body)
        if text.startswith("/"):
            return self.reply("hello", [chip(self.t["book"], "/book")])
        if booking.wants_booking(text):
            return self.start_booking()
        low = text.lower().strip(" !.।")
        if low in {"hi", "hello", "hey", "namaste", "नमस्ते", "हेलो", "good morning", "good evening"}:
            return self.reply("hello", [chip(self.t["book"], "/book")])
        if low in {"thanks", "thank you", "ok thanks", "thankyou", "धन्यवाद", "शुक्रिया", "ok", "okay"}:
            return self.reply("thanks")
        return self.look_up() or self.unknown()
