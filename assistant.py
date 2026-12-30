"""Decides what the receptionist says next.

Order matters: safety rules, then an unfinished booking, then small talk, then the clinic's documents.
"""

import json
import re
import time
from pathlib import Path

import booking
import consent
import llm
import safety
from diary import Diary
from knowledge import Knowledge, Section, load, tokens
from listening import PAGES, Understanding
from patterns import (
    ABOUT,
    ABOUT_BOOKING,
    ANOTHER,
    ASK_THEM,
    BOOK,
    BYE,
    CANCEL,
    COMING,
    DURATION,
    FOR,
    FREE,
    HELLO,
    HUMAN,
    INSTEAD,
    KEEP,
    LEFTOVER,
    MILK_TOOTH,
    MINE,
    MOVE,
    OPENING,
    PERSONAL,
    PRICE,
    QUESTION,
    SPLIT,
    THANKS,
    TIMED,
    TONGUE,
    TOOTH_OUT,
    UPSET,
    WHY_NUMBER,
    chip,
)
from words import T

HERE = Path(__file__).parent
DOCUMENTS = {lang: load(HERE / "kb" / lang) for lang in ("en", "hi", "hl")}


def wording(lang, edits):
    """The clinic's pages in one language, with the changes made on its screen: {(language, page): text}. The Hinglish pages follow
    the English ones: when reception rewrites a page in English only, Hinglish patients get the English until it is rewritten too."""
    return {
        s.id: edits.get((lang, s.id)) or lang == "hl" and edits.get(("en", s.id)) or s.body for s in DOCUMENTS[lang]
    }


CONFIDENT = 0.55  # share of the question that must be covered by a section to answer without AI
CLOSE = 0.3  # below CONFIDENT but above this, offer the topic as a button instead of answering


class Turn(Diary, Understanding):
    """One patient message and everything needed to answer it."""

    def __init__(self, db, session, text, lang, ai=True, address=None):
        self.db, self.token, self.workspace = db, session["token"], session["workspace"]
        self.state, self.raw, self.address = json.loads(session["state"]), text, address
        self.text = text if text.startswith("/") else booking.tidy(text)
        self.speak(lang)
        self.close, self.ai, self.pending, self.look, self.spoke = [], ai and llm.enabled(), None, False, False
        self.got = booking.Details()

    def speak(self, lang):
        self.lang, self.t, self.pages = lang, T[lang], PAGES[lang]

    def reply(self, key, chips=(), kind="plain", **values):
        return {
            "text": self.t[key].format(**{"phone": booking.PHONE_SHOWN, **values}),
            "chips": list(chips),
            "kind": kind,
        }

    def book_chip(self):
        return chip(self.t["book"], "/book")

    def forget(self):
        """Ends whatever was in progress, but remembers what we were talking about."""
        self.state = {
            k: self.state[k]
            for k in ("topic", "gap", "number", "again", "also", "strays", "reason", "alarm", "held")
            if k in self.state
        }

    # -- documents ---------------------------------------------------------

    def knowledge(self):
        return Knowledge(self.documents() + self.taught())

    def taught(self):
        """What reception has answered before."""
        rows = self.db.execute(
            "SELECT * FROM taught WHERE workspace=? AND (lang=? OR ?) ORDER BY id DESC LIMIT 60",
            (self.workspace, "hi" if self.pages == "hi" else "en", self.ai),
        )
        source = "क्लिनिक टीम" if self.pages == "hi" else "Clinic team"
        # Patients see "Clinic team", never the words another patient used to ask.
        return [Section(f"team-{r['id']}", source, r["answer"], r["question"], source) for r in rows]

    def documents(self):
        """The clinic's documents, with any changes the clinic has made on its screen."""
        edits = {
            (r["lang"], r["section"]): r["body"]
            for r in self.db.execute("SELECT lang, section, body FROM edits WHERE workspace=?", (self.workspace,))
        }
        now = wording(self.pages, edits)
        return [Section(s.id, s.title, now[s.id], s.aliases, s.source) for s in DOCUMENTS[self.pages]]

    @staticmethod
    def bare(text):
        """The question without its "how much" or "how long"."""
        return PRICE.sub(" ", DURATION.sub(" ", text))

    def match(self, known, part):
        """The section that answers one question. A question with no topic of its own is about the last topic."""
        bare = self.bare(part)
        topic = next((s for s in known.sections if s.id == self.state.get("topic")), None)
        if not tokens(bare):
            if topic and (DURATION.search(part) or PRICE.search(part)):
                return topic, []
            if PRICE.search(part) and self.state.get("topic") != "?":
                return next(s for s in known.sections if s.id == "prices"), []
            bare = part
        found = known.search(bare)
        if found and found[0].coverage >= CONFIDENT:
            return found[0].section, found
        return None, found

    def look_up(self, text=None):
        """Answers from the documents, one question at a time if they asked several."""
        text = text or self.text
        known = self.knowledge()
        section, found = self.match(known, text)
        self.close = [] if section else [m.section for m in found if CLOSE <= m.coverage < CONFIDENT][:2]
        parts = [p.strip() for p in SPLIT.split(text) if p.strip()][:8]
        hits, missing = [], []
        if len(parts) > 1:
            for part in parts:
                if not tokens(self.bare(part)):
                    continue  # "whiter teeth, what does it cost": the cost of what was just said
                one = self.match(known, part)[0]
                if one and one.id not in [h.id for h in hits]:
                    hits.append(one)
                elif not one and QUESTION.search(part) and tokens(part) and not booking.read(part).any():
                    missing.append(part)
        if not hits or len(hits) == 1 and not missing:
            hits, missing = [section] if section else hits[:1], []

        if not hits:
            return None
        answer = "\n\n".join(h.body for h in hits)
        if len(hits) == 1 and not missing and DURATION.search(text) and not TIMED.search(answer):
            answer = self.t["no_time_for"].format(answer=answer)
        out = self.quote(hits, answer)
        if missing:
            self.remember(missing[0])
            out["text"] += "\n\n" + self.t["part"].format(question=missing[0])
            out["chips"] = [chip(self.t["ask"], "/ask")]
        return out

    def in_their_language(self, section):
        """The rules match words, so they search the page in the patient's script. Hinglish gets the Hinglish page back."""
        if self.lang != "hl" or self.pages != "en":
            return section
        self.pages = "hl"
        ours = next((s for s in self.documents() if s.id == section.id), section)
        self.pages = "en"
        return ours

    def quote(self, sections, text):
        ours = [self.in_their_language(s) for s in sections]
        for s, o in zip(sections, ours, strict=True):
            text = text.replace(s.body, o.body)
        sections = ours
        self.state["topic"] = sections[0].id
        if sections[0].id in FOR:
            self.state["offer"] = "/book"
        self.state.pop("misses", None)
        chips = (
            [self.book_chip()]
            if sections[0].id
            in (
                "consultation",
                "cleaning",
                "filling",
                "root-canal",
                "whitening",
                "braces",
                "children",
                "prices",
                "hours",
                "walk-in",
                "dentists",
            )
            else []
        )
        return {
            "text": text,
            "kind": "answer",
            "chips": chips,
            "source": {
                "title": ", ".join(dict.fromkeys(s.title for s in sections)),
                "file": sections[0].source,
                "text": " ".join(s.body for s in sections),
            },
        }

    def remember(self, question, asked=False, private=False, urgent=False):
        """Notes a question the chat couldn't answer. It waits for a reply only once the patient agrees to ask."""
        self.pending = (
            question[:500],
            asked,
            private,
            urgent,
        )  # written at the end, so a slow AI reply never holds the database

    def write_down(self):
        if not self.pending:
            return
        (question, asked, private, urgent), self.pending = self.pending, None
        same = self.db.execute(
            "SELECT id FROM gaps WHERE session=? AND question=? AND answer IS NULL", (self.token, question)
        ).fetchone()
        self.state["gap"] = (
            same["id"]
            if same
            else self.db.execute(
                "INSERT INTO gaps(session,workspace,question,lang,created) VALUES(?,?,?,?,?)",
                (self.token, self.workspace, question, self.lang, time.time()),
            ).lastrowid
        )
        if asked or private:
            number = (
                self.got.phone
                or self.state.get("number")
                or self.state.get("again")
                or self.token[5:] * self.token.startswith("wa:91")
                or None
            )
            self.db.execute(
                "UPDATE gaps SET asked=max(asked,?), private=?, urgent=max(urgent,?), phone=coalesce(phone,?) WHERE id=?",
                (asked, private, urgent, number, self.state["gap"]),
            )

    def unknown(self, key=None):
        words = self.text.split()
        if key is None and not QUESTION.search(self.text) and len(words) < 4:
            # A stray word or a name is not a question, so it doesn't go on the clinic's list.
            return self.reply("rephrase", [self.book_chip()])
        if key is None and (self.got.when and self.got.service or CANCEL.search(self.text) or MOVE.search(self.text)):
            return self.reply("rephrase", [self.book_chip()])  # a visit we misread, not a question for reception
        # A question about one person ("is my crown ready") must never become an answer for everyone.
        self.remember(self.raw, private=key == "medical" or bool(PERSONAL.search(self.text)))
        chips = [chip(self.t["ask"], "/ask"), self.book_chip()]
        if key is None and self.close and set(tokens(self.text)) & set(tokens(self.close[0].title)):
            out = self.quote(self.close[:1], self.t["partly"].format(answer=self.close[0].body))
            return dict(out, kind="careful", chips=chips)
        if key is None and self.close and not self.state.get("step"):
            return self.reply("close", [chip(s.title, f"/topic {s.id}") for s in self.close] + chips[:1], "careful")
        if key is None:
            self.state["topic"] = "?"  # "how much?" next would be about this, so it can't be answered either
            self.state["misses"] = self.state.get("misses", 0) + 1
            key = "unknown" if self.state["misses"] % 2 else "unknown_again"
        self.state["offer"] = "/ask"
        return self.reply(key, chips, "careful")

    def opening(self):
        """ "Are you open tomorrow at 8?" is worked out from the same hours the diary uses."""
        day = self.got.day
        if self.got.hour is None and re.search(r"\b(right )?now\b|अभी", self.text):
            self.got.hour = booking.now().hour
        hours, named = booking.hours(day), self.named(day)
        section = next(s for s in self.documents() if s.id == ("holidays" if not hours else "hours"))
        if not hours:
            text = self.t["open_no"].format(day=named)
        else:
            span = {
                "day": named,
                "start": booking.show_time(hours.start, self.lang),
                "end": booking.show_time(hours.stop, self.lang),
            }
            late = self.got.hour is not None and self.got.hour not in hours
            text = self.t["open_not_then" if late else "open_yes"].format(
                time=booking.show_time(self.got.hour, self.lang) if late else "", **span
            )
        return self.quote([section], text)

    def opening_and_more(self):
        """Answers "are you open Friday", and anything else they asked with it."""
        out = self.opening()
        parts = [p.strip() for p in SPLIT.split(self.text) if p.strip()]
        rest = [p for p in parts if not OPENING.search(p) and QUESTION.search(p) and tokens(p)]
        missing = []
        known = self.knowledge()
        if not rest and PRICE.search(self.text) and self.got.service:  # no "and" between the two questions
            rest = [f"{booking.SERVICES[self.got.service][self.lang]} {'कीमत' if self.pages == 'hi' else 'price'}"]
        for part in rest[:3]:
            more = self.match(known, part)[0]
            if more:
                more = self.in_their_language(more)
                out["text"] = more.body + "\n\n" + out["text"]
                out["source"]["title"] += f", {more.title}"
                out["source"]["text"] += f" {more.body}"
            else:
                missing.append(part)
        if missing:
            self.remember(missing[0])
            out["text"] += "\n\n" + self.t["part"].format(question=missing[0])
            out["chips"] = [chip(self.t["ask"], "/ask")]
        return out

    def named(self, day):
        away, shown = (day - booking.now().date()).days, booking.show_day(day, self.lang)
        return self.t[{0: "today", 1: "tomorrow"}.get(away, "on")].format(day=shown)

    # -- one turn ----------------------------------------------------------

    def command(self):
        """A button was pressed."""
        name, _, value = self.text[1:].partition(" ")
        step = self.state.get("step")
        if name == "service" and value in booking.SERVICES:
            self.got.service = value
        elif name == "day" and re.fullmatch(r"\d{4}-\d\d-\d\d", value, re.ASCII):
            try:
                self.got.day = booking.date.fromisoformat(value)
            except ValueError:
                return self.next() if step else self.reply("hello", [self.book_chip()])
        elif name == "time" and re.fullmatch(r"\d{1,2}", value, re.ASCII) and int(value) < 24:
            self.got.hour = int(value)
        if self.got.any():
            return (self.fill() or self.next()) if step and step != "ask" else self.start()
        if name == "book":
            return self.start()
        if name == "stop":
            if step != "ask":
                return self.stop()
            self.forget()
            return self.reply("ok", [self.book_chip()])
        if name == "yes" and step == "confirm":
            return self.save() if value == self.ticket() else self.next()  # an old button never confirms a new booking
        if name == "change" and step and step != "ask":
            return self.change(value)
        if name in ("time", "day") and step and step != "ask":
            return self.next(self.t["again"])
        if name == "ask":
            return self.ask()
        if name == "here":
            self.forget()
            return self.reply("asked_here", kind="booked") if step == "ask" else self.reply("ok")
        number = int(value) if re.fullmatch(r"\d{1,12}", value, re.ASCII) else -1
        if name == "move":
            return self.move(number)
        if name == "drop":
            return self.visit_reply("cancel_which", number)
        if name == "cancel":
            return self.cancel(number)
        if name == "coming":
            return self.coming(number) if self.my_visit(number) else self.visit_reply("mine")
        if name == "keep":
            return self.reply("kept" if self.my_visit() else "ok")
        if name == "topic":
            section = next((s for s in self.knowledge().sections if s.id == value), None)
            if section:
                return self.quote([section], section.body)
        return self.reply("hello", [self.book_chip()])

    def call_them(self, key):
        """They need a person. If we already have their number, nobody asks for it again."""
        visit = (
            self.my_visit()
            or self.db.execute(
                "SELECT phone FROM appointments WHERE session=? ORDER BY id DESC LIMIT 1", (self.token,)
            ).fetchone()
        )
        number = (
            self.got.phone
            or self.state.get("number")
            or (visit["phone"] if visit else "")
            or (self.token[5:] if self.token.startswith("wa:91") else "")
        )
        if not number:
            return self.ask(key)
        self.write_down()
        self.reopen()
        self.db.execute(
            "UPDATE gaps SET phone=?, asked=1 WHERE id=? AND session=?", (number, self.state.get("gap"), self.token)
        )
        self.forget()
        return self.reply("sorry_call" if key.startswith("upset") else "asked_call", kind="booked", number=number)

    def ask(self, key="ask_phone"):
        self.write_down()
        number = self.token[5:] if self.token.startswith("wa:91") else self.state.get("number")
        if self.state.get("question"):
            self.remember(self.state.pop("question"), private=True)
            self.write_down()
        if not self.state.get("gap"):
            if not number:
                return self.reply("offer_more")
            self.remember(self.t["callback"], private=True)
            self.write_down()
        self.reopen()
        self.db.execute("UPDATE gaps SET asked=1 WHERE id=? AND session=?", (self.state["gap"], self.token))
        if number:
            self.db.execute("UPDATE gaps SET phone=? WHERE id=? AND session=?", (number, self.state["gap"], self.token))
            self.forget()
            return self.reply("asked", kind="booked")
        self.state["step"] = "ask"
        return self.reply(key, [chip(self.t["here"], "/here")])

    def reopen(self):
        """Reception already closed the question they are asking about, so it goes on the list again."""
        old = self.db.execute(
            "SELECT question, private FROM gaps WHERE id=? AND answer IS NOT NULL", (self.state.get("gap"),)
        ).fetchone()
        if old:
            self.remember(old["question"], private=bool(old["private"]))
            self.write_down()

    def asked(self):
        """We asked for a number to reply on. Returns None if they moved on to something else."""
        self.write_down()
        self.reopen()
        if self.got.phone:
            said = booking.PHONE.sub("", self.raw.translate(booking.DIGITS)).strip(" ,.-")
            more = (
                f"\n{self.raw[:200]}" if len(re.findall(r"[^\W\d_]{2,}", said)) else ""
            )  # "Rohan 90111 22233": the name belongs with it
            self.db.execute(
                "UPDATE gaps SET phone=?, asked=1, question=question || ? WHERE id=? AND session=?",
                (self.got.phone, more, self.state.get("gap"), self.token),
            )
            self.forget()
            return self.reply("asked", kind="booked")
        self.state.pop("step")
        if (
            len(self.text.split()) < 3
            and not QUESTION.search(self.text)
            and not any(c.isdigit() for c in self.text)
            and not booking.find_service(self.text)
        ):
            self.forget()
            return self.reply("asked_here", kind="booked")
        if sum(c.isdigit() for c in self.text) >= 6:
            self.state["step"] = "ask"
            return self.reply("phone_again", [chip(self.t["here"], "/here")])
        return None

    def wants_visit(self):
        got, text = self.got, self.text
        if OPENING.search(text) or ABOUT_BOOKING.search(text):
            return False
        if BOOK.search(text) or got.when and COMING.search(text):
            return True
        if PRICE.search(text) or DURATION.search(text):
            return False
        if got.service and got.day and (got.hour is not None or got.name or got.phone):
            return True
        if got.when and got.service and not (QUESTION.search(text) or FREE.search(text)):
            return True
        if got.day and not QUESTION.search(text) and len(text.split()) <= 6 and not tokens(LEFTOVER.sub(" ", text)):
            return True
        if COMING.search(text) and got.service and not re.search(r"\bdo (i|we) (need|have)\b", text):
            return True
        if COMING.search(text):
            return not tokens(COMING.sub(" ", text)) or bool(got.service)
        # "cleaning tomorrow", "friday 5pm": a time, perhaps a treatment, and nothing else of substance
        rest = LEFTOVER.sub(" ", text)
        if got.service:
            rest = re.sub(rf"(?:{booking.SERVICES[got.service]['match']})\w*", " ", rest, flags=re.I)
        asked = FREE.search(text)  # "2 baje free ho?"
        return (
            got.when
            and not tokens(FREE.sub(" ", re.sub(r"\bbaje\b|बजे", " ", rest)))
            and (bool(got.service or asked) or not QUESTION.search(text))
        )

    def fresh(self, danger):
        """Nothing is in progress."""
        text, offer = self.text, self.state.pop("offer", None)
        if offer == "/cancel" and not danger and self.said_cancel():
            return self.cancel(self.state.pop("cancelling", None))
        if offer == "/cancel" and not danger and not self.got.when:
            if re.search(r"\b(wait|let me|think|later)\b", text):
                return self.visit_reply("cancel_which")
            if booking.REFUSES.search(text):
                return self.reply("kept")
        if danger == "medical":
            return self.unknown("medical")
        if danger == "pain":
            return self.pain()
        if UPSET.search(text):
            return self.upset()
        if ASK_THEM.search(text) and self.state.get("gap"):
            return self.ask()
        if CANCEL.search(text):
            return self.visit_reply("cancel_which")
        if self.got.when and INSTEAD.search(text) and self.my_visit():
            return self.move()
        if MOVE.search(text) and (self.my_visit() or not QUESTION.search(text)):
            return self.move()
        if MINE.search(text):
            return self.visit_reply("mine")
        if self.got.day and OPENING.search(text):
            return self.opening_and_more()
        if self.state.get("again") and ANOTHER.search(text) and not (PRICE.search(text) or OPENING.search(text)):
            self.got.phone = self.got.phone or self.state["again"]
            return self.start()
        if self.wants_visit():
            return self.start()
        if re.search(r"^\W*(yes|yeah|yep|sure|please|haa?n|ji|हाँ|हां|जी)\b.{0,12}$|^\W*(हाँ|हां|जी)\W*$", text, re.I):
            return (
                self.ask()
                if offer == "/ask"
                else self.start()
                if offer == "/book"
                else self.reply("offer_more", [self.book_chip()])
            )
        if offer == "/ask" and booking.YES.search(text) and len(text.split()) < 4:
            return self.ask()
        if (
            booking.NO.search(text)
            and not self.got.when
            or re.search(r"\bwrong (chat|number|person)\b|^\W*never ?mind", text, re.I)
        ):
            return self.reply("ok")
        if HELLO.search(text):
            return self.reply("hello", [self.book_chip()])
        if THANKS.search(text) and not self.got.any():
            return self.reply("thanks")
        if BYE.search(text):
            return self.reply("bye")
        if HUMAN.search(text):
            self.remember(self.raw, asked=True, private=True)
            if self.got.phone:
                return self.asked()
            return self.call_them("human")
        if ABOUT.search(text):
            return self.reply("about", [self.book_chip()])
        if self.got.phone and not tokens(booking.PHONE.sub(" ", text)):
            if offer == "/ask":
                return self.asked()
            self.state.pop("gap", None)
            self.state["number"] = self.got.phone
            return self.reply("got_phone", [self.book_chip(), chip(self.t["ask"], "/ask")])
        if not re.search(r"\w{2,}|[\u0900-\u097F]", text):
            return self.reply("thanks" if re.search(r"[👍🙏❤😊🙂😀😄👌🤝💯✅]", self.raw) else "rephrase")
        return self.look_up() or self.unknown()

    def run(self):
        """Returns one reply or a list of them."""
        if reason := booking.find_reason(self.raw):
            self.state["reason"] = reason
        out = self.respond()
        self.write_down()
        return out

    def respond(self):
        if self.raw.startswith("/"):
            return self.command()
        if self.state.get("alarm") and (out := self.after_alarm()):
            return out
        danger = safety.check(self.raw) or safety.check(self.text)
        if danger == "emergency" or TOOTH_OUT.search(self.raw) and not MILK_TOOTH.search(self.raw):
            return self.emergency()
        step = self.state.get("step")
        moving = INSTEAD.search(self.text) and (
            step not in ("name", "phone", "ask") if step else self.my_visit()
        )  # "make it 3"
        self.got = booking.read(self.raw, "time" if moving or step == "confirm" else step)
        about, _, number = (self.state.get("offer") or "").partition(" ")
        if about in ("/coming", "/moved"):  # the clinic wrote first: a reminder, or a new time
            self.state.pop("offer")
            visit = self.my_visit(int(number))
            if visit and consent.is_yes(self.raw, "coming", dict(visit)):
                return self.coming(visit["id"])
            if (
                visit
                and len(self.text.split()) < 8
                and not self.got.when
                and (booking.REFUSES.search(self.text) or CANCEL.search(self.text))
            ):
                return (
                    self.move(visit["id"])
                    if about == "/moved" and not CANCEL.search(self.text)
                    else self.visit_reply("cancel_which", visit["id"])
                )
        if about == "/book" and not step and consent.is_yes(self.raw, "book", {}):
            self.state.pop("offer")
            return self.start()
        if asked := TONGUE.fullmatch(self.raw):
            self.speak(asked.lastgroup[:2])
            return self.next() if step and step != "ask" else self.reply("hello", [self.book_chip()])
        if self.state.get("offer") == "/cancel" and KEEP.fullmatch(self.raw):
            self.state.pop("offer")
            self.state.pop("cancelling", None)
            return self.reply("kept")
        if WHY_NUMBER.search(self.raw) and not self.got.phone:
            why = self.reply("why_number")
            return [why, self.next(self.t["back"])] if step and step != "ask" else why
        digits = re.sub(r"[\s().+-]", "", self.raw.translate(booking.DIGITS))
        if step == "confirm" and not self.state.get("moving") and re.fullmatch(r"\d{7,15}", digits):
            if not self.got.phone:
                return self.next(self.t["phone_again"] + "\n\n")
            self.state["phone"] = self.got.phone  # a bare number at the last check is a correction
            return self.next(self.t["changed"])
        self.spoke = bool(self.state.pop("spoke", None))
        if self.spoke and step == "confirm" and self.said_yes():
            return self.next()  # reception wrote in between, so "ok" may be meant for them: show the visit again
        if self.ai and not self.simple():
            before, got = json.dumps(self.state), self.got
            out = self.think(danger)
            if out:
                return out
            self.state, self.got, self.pending = json.loads(before), got, None  # the AI was busy: the rules carry on
        self.pages = (
            "hi" if re.search(r"[\u0900-\u097F]", self.raw) else "en"
        )  # the rules match words, so the page must be in the same script
        if step == "ask":
            answer = None if danger else self.asked()
            if answer:
                return answer
            self.state.pop("step", None)
        elif step:
            return self.in_booking(danger)
        return self.fresh(danger)
