"""Acts on what the AI understood (mind.py). It chooses the reply; it never books, moves or cancels without consent.py."""

import json
import re
import time

import booking
import llm
import mind
import safety
from patterns import (
    ASK_TEAM,
    BOOK,
    BYE,
    CHILD,
    FOR,
    HAGGLE,
    HELLO,
    KNOCKED,
    MILK_TOOTH,
    PERSONAL,
    PRICE,
    QUESTION,
    REQUEST,
    THANKS,
    TOOTH_OUT,
    WRONG_NAME,
    YOUNG,
    chip,
)
from words import MOODS

PAGES = {"en": "en", "hl": "hl", "hi": "hi"}  # which of the clinic's pages each language reads from


class Understanding:
    """The part of a turn that uses the AI."""

    def simple(self):
        """Messages that need no AI: a plain answer to what was just asked. Quicker for the patient, and it saves the free quota."""
        step, got, words = self.state.get("step"), self.got, len(self.text.split())
        if not re.search(r"\w", self.raw):  # "🙏" or "..."
            return True
        if "?" in self.raw:
            return False
        if step == "confirm" or self.state.get("offer") == "/cancel":
            return self.said_yes() if step == "confirm" else self.said_cancel()
        if step == "name":
            return bool(got.name) and words <= 6 and not (got.when or got.service)
        if step in ("phone", "ask"):
            return bool(got.phone) and words <= 5
        if step == "time":
            return got.hour is not None and words <= 2 and not got.day
        if step == "day":
            return got.day is not None and words <= 2 and got.hour is None
        return not step and bool(
            HELLO.search(self.text)
            or BYE.search(self.text)
            or THANKS.search(self.text)
            and words <= 3
            and not got.any()
            and not self.state.get("offer")
        )

    def understand(self):
        """What the AI makes of the message, given the conversation so far."""
        rows = self.db.execute(
            "SELECT role, body FROM messages WHERE session=? ORDER BY id DESC LIMIT 8", (self.token,)
        ).fetchall()
        talk = [
            f"{'patient' if r['role'] == 'patient' else 'clinic'}: {json.loads(r['body'])['text'][:300]}"
            for r in reversed(rows)
        ]
        step, visit = self.state.get("step"), self.my_visit()
        asking = (
            "their mobile number, or to wait for a reply here"
            if step == "ask"
            else "to confirm the visit"
            if step == "confirm"
            else step or ""
        )
        if self.state.get("offer") == "/cancel":
            asking = "whether to cancel their visit"
        have = {k: v for k, v in self.shown().items() if v}
        booked = "{service}, {day} at {time}".format(**self.shown(visit)) if visit else "none"
        options = [c["label"] for c in json.loads(rows[0]["body"]).get("chips") or []] if rows else []
        try:
            return mind.understand(
                self.raw,
                lang=self.lang,
                pages=self.documents() + self.taught(),
                talk=talk,
                options=options,
                booked=booked,
                asking=f"{asking}. Details so far: {have}" if step and step != "ask" else asking,
                who=self.address or self.token,
            )
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):  # an answer in a shape nobody expected
            llm.log.exception("The AI's answer couldn't be used")
            return None

    def emergency(self):
        """Sends them for help at once, and puts a red line on reception's screen."""
        self.forget()
        visit = self.my_visit()
        known = booking.find_phone(self.raw) or self.state.get("number") or (visit["phone"] if visit else "")
        open_alarm = self.db.execute(
            "SELECT id FROM gaps WHERE id=? AND session=? AND urgent=1 AND answer IS NULL",
            (self.state.get("alarm"), self.token),
        ).fetchone()
        if open_alarm:  # they are still here: one alert, with everything they wrote
            self.db.execute(
                "UPDATE gaps SET question=substr(question || char(10) || ?, 1, 900) WHERE id=?",
                (self.raw[:300], open_alarm["id"]),
            )
            grave = safety.check(self.raw) == "emergency" and not TOOTH_OUT.search(self.raw)
            return self.reply("emergency" if grave else "alarm_again", kind="emergency")
        self.remember(self.raw, asked=True, private=True, urgent=True)
        self.write_down()
        self.state["alarm"] = self.state.get("gap")
        if known:
            self.db.execute(
                "UPDATE gaps SET phone=? WHERE id=? AND session=?", (known, self.state["alarm"], self.token)
            )
        out = self.alarm()
        if not known:
            out["text"] += "\n\n" + self.t["your_number"]
        return out

    def after_alarm(self):
        """The next messages after an emergency belong to it: a number for reception, or a question no chat should answer."""
        gap = self.db.execute(
            "SELECT * FROM gaps WHERE id=? AND session=? AND urgent=1 AND answer IS NULL AND created>?",
            (self.state.get("alarm"), self.token, time.time() - 1800),
        ).fetchone()
        if not gap:
            self.state.pop("alarm", None)
            return None
        phone = booking.find_phone(self.raw)
        if phone:
            self.db.execute("UPDATE gaps SET phone=? WHERE id=?", (phone, gap["id"]))
            return self.reply("alarm_number", kind="emergency")
        if (
            safety.check(self.raw)
            or TOOTH_OUT.search(self.raw)
            or re.search(
                r"\b(tooth|teeth|daant|dant|blood|bleed\w*|khoon|wash|coming|on (my|the) way|aa rah\w+|swell\w*|pain|dard)\b|दाँत|दांत|ख़ून|खून|दर्द",
                self.raw,
                re.I,
            )
        ):
            self.got = booking.Details()
            return self.emergency()
        if (self.got.when or BOOK.search(self.raw)) and not self.state.get("held"):
            self.state["held"] = 1  # said once; if they still want the visit after this, they get it
            self.got = booking.Details()
            return self.reply("alarm_first", kind="emergency")
        return None

    def alarm(self):
        if TOOTH_OUT.search(self.raw) and not MILK_TOOTH.search(self.raw):
            now, today = booking.now(), booking.hours(booking.now().date())
            is_open = now.hour in today
            return self.reply(
                "knocked",
                kind="emergency",
                open=self.t["open_now"].format(until=booking.show_time(today.stop, self.lang))
                if is_open
                else self.t["shut_now"],
            )
        return self.reply("emergency", kind="emergency")

    def think(self, danger):
        """Acts on what the AI understood. Every booking, move and cancellation still goes through the same code and the patient's own yes."""
        m = self.understand()
        if not m:
            return None
        self.speak(m.lang)
        step, offer = self.state.get("step"), self.state.pop("offer", None)
        plain, self.got = self.got, m.visits[0] if m.visits else booking.Details()
        if booking.NAME_FIX.search(self.raw) and plain.name:
            self.got.name = plain.name  # "Asha nahi, Usha Kulkarni likho": the second one is right
        if m.intent in (
            "book",
            "move",
            "change_detail",
            "agree",
        ):  # a date the AI overlooked but the rules can read, like "5th january"
            for key in ("service", "day", "hour", "name"):
                if getattr(self.got, key) is None and not (key == "hour" and (self.got.low or self.got.high < 24)):
                    setattr(self.got, key, getattr(plain, key))
        soon = booking.now().date(), booking.now().date() + booking.timedelta(15)
        if self.got.day and not soon[0] <= self.got.day <= soon[1] and plain.day and soon[0] <= plain.day <= soon[1]:
            self.got.day = plain.day  # the AI slipped a year or a week; the rules count days
        self.got.phone = booking.find_phone(self.raw)
        if m.intent == "emergency" and not (KNOCKED.search(self.raw) and not danger == "emergency"):
            return self.emergency()
        if m.intent == "emergency":
            m.intent = "pain"
        if m.intent not in ("cancel", "my_visit", "upset") and YOUNG.search(self.raw) and CHILD.search(self.raw):
            self.forget()  # whatever was being booked for this child
            return self.too_young(m)
        if m.intent in ("book", "pain") and not self.got.service and booking.find_reason(self.raw):
            self.got.service, self.got.checkup_first = "checkup", True
        if self.got.hour is None and not self.got.low and self.got.high == 24:
            self.got.low, self.got.high = plain.low, plain.high
        if danger != "medical" and m.intent in ("book", "pain", "question", "off_topic"):
            self.pages = PAGES[self.lang]
            for page in mind.left_out(self.raw, m.answer, self.documents()):
                m.answer = f"{m.answer}\n\n{page.body}".strip()
                m.sources = [*m.sources, page]
                about = mind.BRANDS.get(page.id) or mind.HOW_MUCH
                m.unanswered = [q for q in m.unanswered if not about.search(q)]
        side = self.told(m, danger)
        sure = m.intent in ("agree", "question", "book", "thanks")
        if step == "confirm" and danger != "medical" and self.said_yes(sure):
            out = self.save()
            return [dict(side, chips=[]) if side else None, *(out if isinstance(out, list) else [out])][
                0 if side else 1 :
            ]
        if offer == "/cancel" and self.said_cancel():
            return self.cancel(self.state["cancelling"])
        out = self.act(m, step if step != "ask" else None, offer, side)
        out = out if isinstance(out, list) else [out] if out else []
        if side:
            return [dict(side, chips=[]) if out else side, *out]
        return out

    def too_young(self, m):
        """No times for a child the clinic doesn't see, but a price they asked about is still answered."""
        self.pages = PAGES[self.lang]
        pages = {p.id: p.body for p in self.documents()}
        lines = [
            f"{safety.sentences(pages['children'])[0]} {self.t['too_young']} {self.t['call_us'].format(phone=booking.PHONE_SHOWN)}"
        ]
        priced = [p.id for p in m.sources if p.id in mind.PRICED]
        if not priced and mind.HOW_MUCH.search(self.raw):
            found = self.look_up()
            priced = [p for p in mind.PRICED if found and pages[p] in found["text"]]
        return {"text": "\n\n".join(lines + [pages[p] for p in priced[:2]]), "chips": [], "kind": "plain"}

    def told(self, m, danger):
        """The answer to anything they asked, or None."""
        if m.intent == "pain" and danger == "medical":
            m.unanswered = m.unanswered or [self.raw[:200]]
        elif danger == "medical" or m.intent == "medical_advice":
            out = self.unknown("medical")
            if (
                m.answer and m.sources and not any(p.id == "comfort" for p in m.sources)
            ):  # "is it safe for my mother, and what does it cost": the price is no secret
                out["text"] += "\n\n" + m.answer
            return out
        who, day = booking.find_dentist(self.raw), booking.find_day(booking.tidy(self.raw))
        if m.intent == "question" and who and day and self.away(who, day):
            self.speak(m.lang)
            days = [d for d in self.days() if any(who in names for names in self.free(d).values())][:3]
            out = self.reply(
                "away_then",
                [self.book_chip()],
                dentist=booking.DENTISTS[who][self.lang],
                day=booking.show_day(day, self.lang),
            )
            if days:
                out["text"] += " " + self.t["next_in"].format(
                    days=", ".join(booking.show_day(d, self.lang) for d in days)
                )
            return out
        out = None
        if (
            m.intent in ("unclear", "question")
            and not (m.answer or m.sources or m.unanswered or self.state.get("step"))
            and QUESTION.search(self.raw)
            and len(self.raw.split()) > 2
        ):
            lang = self.lang
            self.pages = "hi" if re.search(r"[\u0900-\u097F]", self.raw) else "en"
            out = self.look_up()  # the rules may still know it
            self.pages = PAGES[lang]
            if out:
                return out
            m.unanswered = [self.raw[:200]]  # a real question nobody could place: the team should see it
        if m.intent == "pain" and m.unanswered:
            # "Is it serious?" is for the dentist. Reception sees the whole message, and the answer stays between them.
            self.remember(self.raw, asked=True, private=True)
            self.look = True
        if m.intent == "pain" and not QUESTION.search(self.raw):
            return None  # somebody in pain needs a time, not a price
        if m.intent == "upset" or not (QUESTION.search(self.raw) or PRICE.search(self.raw)) and m.intent != "question":
            return None  # they asked nothing, so nothing is explained
        if (
            m.intent in ("book", "move")
            and self.got.when
            and (REQUEST.search(self.raw) or all(s.id == "hours" for s in m.sources))
            and not PRICE.search(self.raw)
        ):
            return None  # "can I come at 4 tomorrow" is answered by offering the time
        if m.intent == "my_visit" and not any(s.id in ("bring", "location", "payment") for s in m.sources):
            return None
        if HAGGLE.search(self.raw) and m.intent in ("question", "book", "off_topic", "upset"):
            price = [p for p in m.sources if p.id in mind.PRICED][:1]
            out = self.quote(price, price[0].body) if price else self.reply("bargain")
            out["text"] = f"{price[0].body}\n\n{self.t['bargain']}" if price else self.t["bargain"]
            self.remember(self.raw)
            self.state["offer"] = "/ask"
            out["chips"] = [chip(self.t["ask"], "/ask"), self.book_chip()]
            return out
        if m.answer and m.sources:
            out = self.quote(m.sources, m.answer)
        elif m.sources and m.intent == "question":  # the AI's wording was refused, so the clinic's own is used
            self.pages = PAGES[self.lang]
            ours = {s.id: s for s in self.documents()}
            pages = [ours.get(s.id, s) for s in m.sources[:2]]
            out = self.quote(pages, "\n\n".join(s.body for s in pages))
        if m.unanswered and m.intent not in ("pain", "upset", "wants_person", "cancel", "move", "my_visit"):
            questions = (
                m.unanswered if len(m.unanswered) == 1 and not m.whole else [self.raw]
            )  # several at once: pass on their own words, so none gets lost
            self.remember(questions[0], private=bool(PERSONAL.search(questions[0]) or safety.check(questions[0])))
            if ASK_TEAM.search(self.raw) and not out and not self.state.get("step"):
                return self.ask()  # they asked us to pass it on, so there is nothing left to offer
            self.state["offer"] = "/ask"
            if out:
                out["text"] += "\n\n" + self.t["part"].format(question="” / “".join(m.unanswered))
                out["chips"] = [chip(self.t["ask"], "/ask")]
            else:
                self.state["misses"] = self.state.get("misses", 0) + 1
                out = self.reply(
                    "unknown" if self.state["misses"] % 2 else "unknown_again",
                    [chip(self.t["ask"], "/ask"), self.book_chip()],
                    "careful",
                )
        return out

    def act(self, m, step, offer, side):
        """The booking side of the message. Returns the reply, or None if there is nothing to do but answer."""
        got, intent = self.got, m.intent
        if intent in ("upset", "wants_person"):
            again = self.state.get("step") == "ask"
            self.forget()
            self.remember(self.raw, asked=True, private=True)
            if again and not got.phone and intent == "upset":
                return self.ask("upset_more")
            return self.call_them("upset" if intent == "upset" else "human")
        if intent == "cancel":
            return self.stop() if step and not self.my_visit() else self.visit_reply("cancel_which")
        if intent == "move" and (self.my_visit() or not step):
            return self.fill() or self.next(self.t["changed"]) if self.state.get("moving") and got.when else self.move()
        if intent == "my_visit":
            mine = self.visit_reply("mine")
            visit = self.my_visit()
            if visit and PRICE.search(self.raw):  # "when is it, and how much should I bring?"
                page = {"checkup": "consultation"}.get(visit["service"], visit["service"])
                self.pages = PAGES[self.lang]
                mine["text"] += "".join(f"\n\n{p.body}" for p in self.documents() if p.id == page)
            return [mine, *([self.next(self.t["back"])] if step else [])]
        if intent == "stop_booking" and step:
            return self.stop()
        if intent == "off_topic":
            self.state["strays"] = self.state.get("strays", 0) + 1  # never the same line twice in a row
            return [
                self.chatty(m, ("off_topic", "off_topic_2", "off_topic_3")[(self.state["strays"] - 1) % 3], []),
                *([self.next(self.t["back"])] if step else []),
            ]
        if intent == "wait":
            return dict(self.next(), text=self.t["take_time"]) if step else self.reply("ok")
        if offer == "/cancel" and intent in ("agree", "refuse", "unclear"):
            return (
                self.reply("kept")
                if intent == "refuse"
                else dict(self.visit_reply("cancel_which"), text=self.t["need_yes"])
            )
        if self.state.get("step") == "ask":
            if got.phone or intent in ("agree", "refuse", "thanks") and not got.any():
                return self.asked()
            self.state.pop("step")
        if step:
            return self.carry_on(m, step, side)
        if (
            got.name
            and WRONG_NAME.search(self.raw)
            and not (got.when or got.service or got.phone)
            and (visit := self.my_visit())
        ):
            self.db.execute(
                "UPDATE appointments SET name=?, changed=? WHERE id=? AND session=?",
                (got.name, time.time(), visit["id"], self.token),
            )
            return dict(self.visit_reply("mine"), text=self.t["renamed"].format(name=got.name))
        if intent == "pain":
            out = self.pain()
            return dict(out, text=out["text"] + "\n\n" + self.t["look"]) if self.look else out
        if intent == "agree" and offer == "/ask":
            return self.ask()
        if (
            intent == "book"
            or got.any()
            and intent not in ("question", "medical_advice")
            or intent == "agree"
            and offer == "/book"
        ):
            if got.phone and not (got.service or got.when or got.name) and intent != "book":
                self.state["number"] = got.phone
                return self.reply("got_phone", [self.book_chip(), chip(self.t["ask"], "/ask")])
            return self.begin(m)
        if side:
            return None
        says = {
            "greeting": "hello",
            "thanks": "thanks",
            "goodbye": "bye",
            "about_bot": "about",
            "off_topic": "off_topic",
            "refuse": "ok",
            "agree": "offer_more",
            "stop_booking": "ok",
        }
        return self.chatty(
            m, says.get(intent, "rephrase"), [self.book_chip()] if intent not in ("thanks", "goodbye", "refuse") else []
        )

    def chatty(self, m, key, chips):
        """Small talk: the AI names the mood, and the words are ours. The same line never comes twice in a row."""
        out = self.reply(key, chips)
        lines = MOODS[self.lang].get(m.mood)
        if lines and (
            key.startswith(("off_topic", "thanks"))
            or key == "about"
            and m.mood == "languages"
            or key in ("hello", "rephrase")
            and m.mood in ("personal", "joking")
        ):
            turn = self.state["strays"] = self.state.get("strays", 0) + 1
            fresh = [x for x in lines if x != self.last_line()]
            if fresh:
                out["text"] = fresh[turn % len(fresh)]
        return out

    def last_line(self):
        row = self.db.execute(
            "SELECT body FROM messages WHERE session=? AND role='desk' ORDER BY id DESC LIMIT 1", (self.token,)
        ).fetchone()
        return json.loads(row["body"])["text"] if row else ""

    def begin(self, m):
        """Starts a booking, and lines up the others if they asked for more than one."""
        queue = [
            {
                "service": v.service or self.got.service or "checkup",
                "day": str(v.day) if v.day else None,
                "hour": v.hour,
                "name": v.name,
            }
            for v in m.visits[1:]
        ]
        self.state["also"] = queue
        first = self.got.service
        prefix = (
            self.t["one_by_one"].format(service=booking.SERVICES[first][self.lang].lower()) if queue and first else ""
        )
        out = self.start(prefix)
        if not self.state.get("also"):
            self.state.pop("also", None)
        return out

    def carry_on(self, m, step, side):
        """The next thing to say while a booking is in progress."""
        got, before = self.got, dict(self.state)
        if m.intent == "question" and side:
            got.service = None  # "how much is a check-up" is a question, not a choice
        if m.intent == "pain" and not self.state.get("service"):
            got.service = got.service or "checkup"
        for later, v in zip(self.state.get("also") or [], m.visits[1:], strict=False):
            later["name"] = later.get("name") or v.name  # "Priya, and my husband is Amit"
        if len(m.visits) > 1 and not self.state.get("also") and not self.state.get("moving"):
            self.state["also"] = [
                {
                    "service": v.service or got.service or self.state.get("service") or "checkup",
                    "day": str(v.day) if v.day else None,
                    "hour": v.hour,
                    "name": v.name,
                }
                for v in m.visits[1:]
            ]
        problem = self.fill()
        keys = ("service", "day", "hour", "name", "phone", "dentist", "between")
        changed = any(before.get(k) != self.state.get(k) for k in keys)
        if side:
            return problem or self.next(self.t["back"])
        if problem:
            return problem
        if changed:
            fixing = any(before.get(k) is not None and before.get(k) != self.state.get(k) for k in keys[:-1])
            early = [
                str(self.state[k])
                for k in ("name", "phone")
                if before.get(k) != self.state.get(k) and step in ("service", "day", "time")
            ]
            return self.next(
                self.t["changed"]
                if fixing
                else self.t["checkup_first"]
                if got.checkup_first
                else self.t["noted"].format(details=", ".join(early))
                if early
                else self.noted()
            )
        if m.intent == "change_detail" or m.intent == "refuse" and step == "confirm":
            return self.clear(m.detail) if m.detail else self.change("")
        if step == "confirm" and m.intent == "agree":
            return self.next(self.t["need_yes"] + "\n\n")  # it sounded like a yes, but only a clear one books
        if step == "service" and m.intent in ("agree", "unclear", "book"):
            self.state["service"] = FOR.get(self.state.get("topic"), "checkup")
            return self.next(self.t["as_checkup"] if self.state["service"] == "checkup" else self.noted())
        if step == "phone" and sum(c.isdigit() for c in self.raw) >= 4:
            return self.prompt("phone", "phone_again")
        if step == "name" and not got.any():
            return self.prompt("name", "name_again")
        choices = (
            self.days()
            if step == "day"
            else self.wanted(booking.date.fromisoformat(self.state["day"]))
            if step == "time"
            else []
        )
        if choices and (booking.ANY.search(self.text) or m.intent == "agree" and len(choices) == 1):
            setattr(got, "day" if step == "day" else "hour", choices[0])
            return self.fill() or self.next()
        if choices and m.intent == "agree":
            return self.next(self.t["pick"])  # "yes" to a list of times isn't a choice
        return self.next("" if got.any() else self.t["again"])
