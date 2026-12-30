"""Booking, moving and cancelling, step by step. Everything that changes the diary is in here."""

import re
import sqlite3
import time

import booking
import consent
import store
from patterns import BOOK, COMING, FOR, HALF, HOLD, HURTS, OPENING, QUESTION, SEE, UPSET, chip

MOST_VISITS = 4  # upcoming visits one phone number or one chat can hold


class Diary:
    """The part of a turn that deals with visits."""

    def free(self, day):
        """{hour: the dentists who are free then}, only counting the one they asked for, if they did."""
        asked = self.state.get("dentist")
        here = [d for d in booking.DENTISTS if booking.works(d, day) and asked in (None, d)]
        here.sort(key=lambda d: d != self.state.get("prefer"))
        rows = self.db.execute(
            "SELECT dentist, hour FROM appointments WHERE workspace=? AND day=? AND status IN ('booked','blocked') AND id IS NOT ?",
            (self.workspace, str(day), self.state.get("moving")),
        )
        busy = {(r["dentist"], r["hour"]) for r in rows}
        times = {h: [d for d in here if (d, h) not in busy] for h in booking.open_slots(day, ())}
        return {h: who for h, who in times.items() if who}

    def slots(self, day):
        return list(self.free(day))

    def away(self, dentist, day):
        """Whether reception has closed this dentist's whole day."""
        return bool(
            self.db.execute(
                "SELECT 1 FROM away WHERE workspace=? AND day=? AND dentist=?", (self.workspace, str(day), dentist)
            ).fetchone()
        )

    def wanted(self, day):
        """Free times on a day that fit the part of the day they asked for."""
        low, high = self.state.get("between", (0, 24))
        return [h for h in self.slots(day) if low <= h < high]

    def days(self):
        today = booking.now().date()
        return [d for d in (today + booking.timedelta(n) for n in range(15)) if self.slots(d)]

    def my_visit(self, number=None):
        """This patient's next visit. They can only ever change their own."""
        now = booking.now()
        rows = self.db.execute(
            """SELECT * FROM appointments WHERE session=? AND workspace=? AND status='booked'
            AND (day>? OR (day=? AND hour>?)) ORDER BY day,hour""",
            (self.token, self.workspace, str(now.date()), str(now.date()), now.hour),
        ).fetchall()
        return next((r for r in rows if number in (None, r["id"])), None)

    def shown(self, visit=None):
        s = dict(visit) if visit else self.state
        out = {"name": s.get("name"), "phone": s.get("phone")}
        if s.get("service"):
            out["service"] = booking.service_name(s["service"], self.lang)
            who = s.get("dentist")
            if not who and s.get("day") and s.get("hour") is not None:
                who = next(iter(self.free(booking.date.fromisoformat(s["day"])).get(s["hour"], [])), None)
            if who:
                out["service"] = self.t["with"].format(service=out["service"], dentist=booking.DENTISTS[who][self.lang])
        if s.get("day"):
            out["day"] = booking.show_day(s["day"], self.lang)
        if s.get("hour") is not None:
            out["time"] = booking.show_time(s["hour"], self.lang)
        return out

    def prompt(self, step, key=None, prefix="", **values):
        """Ask for the next missing detail."""
        self.state["step"], chips = step, []
        if step == "service":
            chips = [chip(s[self.lang], f"/service {k}") for k, s in booking.SERVICES.items()]
        elif step == "day":
            hour = self.state.get("hour")
            fits = [
                d for d in self.days() if (hour in self.slots(d) if hour is not None else self.wanted(d))
            ] or self.days()
            chips = [chip(booking.show_day(d, self.lang), f"/day {d}") for d in fits[:5]]
        elif step == "time":
            day = booking.date.fromisoformat(self.state["day"])
            chips = [chip(booking.show_time(h, self.lang), f"/time {h}") for h in self.wanted(day) or self.slots(day)]
        elif step == "confirm":
            chips = [
                chip(self.t["move_yes" if self.state.get("moving") else "yes"], f"/yes {self.ticket()}"),
                chip(self.t["change"], "/change"),
            ]
            if self.state.get("moving"):
                key, chips = "move", chips[:1]
                values["old"] = self.state["old"]
                visit, day = self.my_visit(self.state["moving"]), booking.date.fromisoformat(self.state["day"])
                now = self.state.get("dentist") or next(iter(self.free(day).get(self.state["hour"], [])), None)
                if visit and now and visit["dentist"] in booking.DENTISTS and visit["dentist"] != now:
                    prefix += self.t["other_dentist"].format(dentist=booking.DENTISTS[visit["dentist"]][self.lang])
        out = self.reply(key or step, chips + [chip(self.t["stop"], "/stop")], "booking", **{**self.shown(), **values})
        out["text"] = prefix + out["text"]
        return out

    def stop(self):
        moving = self.state.get("moving")
        self.forget()
        self.state.pop("also", None)
        return self.reply("still_yours" if moving else "stopped", [] if moving else [self.book_chip()])

    def ticket(self):
        return f"{self.state.get('day')}.{self.state.get('hour')}"

    def start(self, prefix=""):
        """Begin a booking with whatever they have already told us."""
        self.forget()
        self.state["step"] = "service"
        both = (
            []
            if self.raw.startswith("/") or self.state.get("also")
            else booking.find_services(booking.PHONE.sub(" ", self.text))
        )
        if len(both) > 1:  # "father for a check-up and me for cleaning"
            self.got.service, self.state["also"] = both[0], [{"service": both[1]}]
            prefix += self.t["one_by_one"].format(service=booking.SERVICES[both[0]][self.lang].lower())
        self.known_phone()
        if self.got.checkup_first:
            prefix += self.t["checkup_first"]
        problem = self.fill()
        if not self.state.get("service"):
            # They were just asking about cleaning, or want "to see the dentist": no need to ask what for.
            guess = "checkup" if SEE.search(self.text) else FOR.get(self.state.get("topic"))
            if guess:
                self.state["service"] = guess
                prefix += self.t["noted"].format(details=booking.SERVICES[guess][self.lang])
        if (
            problem
            or self.state.get("name")
            and self.state.get("phone")
            and self.state.get("hour") is not None
            and not self.got.checkup_first
        ):
            return problem or self.next()
        return self.next(prefix or self.noted() or ("" if self.state.get("service") else self.t["happy"]))

    def noted(self):
        """Shows what we have understood when we still have to ask what the visit is for."""
        shown = self.shown()
        details = [str(shown[k]) for k in ("day", "time") if shown.get(k)]
        return self.t["noted"].format(details=", ".join(details)) if details and not self.state.get("service") else ""

    def known_phone(self):
        """WhatsApp tells us their number, and some people type it before we ask."""
        number = self.token[5:] if self.token.startswith("wa:91") else self.state.get("number")
        if number:
            self.state["phone"] = number

    def fill(self):
        """Take every booking detail in the message. Returns a reply only if one of them can't be used."""
        got, s = self.got, self.state
        if got.dentist:
            s["dentist"] = got.dentist
        for key in ("service", "name", "phone"):
            if getattr(got, key) and not s.get("moving"):  # moving a visit changes its time and nothing else
                s[key] = getattr(got, key)
        if got.hour is not None:
            s["hour"] = got.hour
            s.pop("between", None)
        elif got.low > 0 or got.high < 24:
            s["between"] = (got.low, got.high)
            s.pop("hour", None)
        if got.day:
            s.pop("day", None)
            today = booking.now().date()
            if got.day < today or got.day > today + booking.timedelta(14) or not self.slots(got.day):
                key = (
                    "day_past"
                    if got.day < today
                    else "day_closed"
                    if not booking.hours(got.day)
                    else "day_far"
                    if got.day > today + booking.timedelta(14)
                    else "dentist_off"
                    if s.get("dentist") and not booking.works(s["dentist"], got.day)
                    else "dentist_day"
                    if s.get("dentist")
                    else "day_again"
                )
                return self.prompt("day", key, asked=self.named(got.day), dentist=self.dentist())
            s["day"] = str(got.day)
        return None

    def next(self, prefix=""):
        """The first detail still missing, or the final check."""
        s = self.state
        if s.get("hour") is not None and not any(s["hour"] in booking.hours(d) for d in self.days()):
            prefix += self.t["never_then"].format(asked=booking.show_time(s.pop("hour"), self.lang))
        if not s.get("service"):
            return self.prompt("service", prefix=prefix)
        if not s.get("day"):
            return self.prompt("day", prefix=prefix)
        day = booking.date.fromisoformat(s["day"])
        if HALF.search(self.raw) and not self.got.phone and (self.got.when or s.get("hour") is None):
            prefix = self.t["on_the_hour"] + prefix
        if s.get("hour") is not None and s["hour"] not in self.slots(day):
            hour, today = s.pop("hour"), booking.hours(day)
            asked = booking.show_time(hour, self.lang)
            if today and hour not in today:
                return self.prompt(
                    "time",
                    "shut_then",
                    prefix,
                    asked=asked,
                    start=booking.show_time(today.start, self.lang),
                    end=booking.show_time(today.stop, self.lang),
                )
            return self.prompt(
                "time",
                "dentist_time" if s.get("dentist") else "time_again",
                prefix,
                asked=asked,
                dentist=self.dentist(),
            )
        if s.get("hour") is None and not self.wanted(day) and any(self.wanted(d) for d in self.days()):
            shown = booking.show_day(
                s.pop("day"), self.lang
            )  # "after work": another day suits them better than another time
            return self.prompt("day", "window_days", prefix, day=shown)
        if s.get("hour") is None:
            return self.prompt("time", None if self.wanted(day) else "time_window", prefix)
        if not s.get("name"):
            return self.prompt("name", prefix=prefix)
        if not s.get("phone"):
            short = re.search(r"(?<![\d₹])\d{3,5}[ -]?\d{3,4}(?!\d)", self.raw.translate(booking.DIGITS))
            if short and not self.got.phone:
                prefix = self.t["short_number"].format(number=short[0]) + prefix
            if prefix == self.t["noted"].format(details=s["name"]):
                prefix = ""  # the next line thanks them by name already
            return self.prompt("phone", prefix=prefix)
        return self.prompt("confirm", prefix=prefix)

    def dentist(self):
        return booking.DENTISTS[self.state["dentist"]][self.lang] if self.state.get("dentist") else ""

    def said_yes(self, question=False):
        """A clear yes to exactly the visit on the screen."""
        s = self.state
        dentist = s.get("dentist") or next(
            iter(self.free(booking.date.fromisoformat(s["day"])).get(s["hour"], [])), None
        )
        shown = {**{k: s.get(k) for k in ("service", "day", "hour", "name", "phone")}, "dentist": dentist}
        return (
            consent.is_yes(self.raw, "move" if s.get("moving") else "book", shown)
            or question
            and not s.get("moving")
            and not self.spoke
            and consent.is_yes_with_question(self.raw, shown)
        )

    def said_cancel(self):
        """The same for "Shall I cancel this visit?", and only for the visit they were shown."""
        visit = self.my_visit(self.state["cancelling"]) if self.state.get("cancelling") else None
        return bool(visit) and consent.is_yes(self.raw, "cancel", dict(visit))

    def in_booking(self, danger):
        step, text, got = self.state["step"], self.text, self.got
        if step == "confirm" and not danger and self.said_yes():
            return self.save()
        asks = bool(QUESTION.search(text))
        if booking.STOP.search(text) and not re.search(
            r"\?|\b(fees?|free|how|policy|do i|is there|can i|charges?|pay)\b", text
        ):
            return self.stop()
        if HOLD.search(text) and not got.any():
            return dict(self.next(), text=self.t["take_time"])
        if danger == "medical":
            return [dict(self.unknown("medical"), chips=[]), self.next(self.t["back"])]
        if (
            step == "service"
            and not got.service
            and FOR.get(self.state.get("topic"))
            and (BOOK.search(text) or booking.YES.search(text))
        ):
            got.service, asks = FOR[self.state["topic"]], False  # they asked about it a moment ago
        if step == "service" and not got.service and (booking.find_reason(self.raw) or HURTS.search(self.raw)):
            got.service = "checkup"  # pain, or a treatment only a dentist can choose, starts with a check-up
        if step == "day" and booking.ANY.search(text) and not got.when:
            got.day = next(iter(self.days()), None)
        elif step == "time" and booking.ANY.search(text) and not got.when:
            got.hour = next(iter(self.slots(booking.date.fromisoformat(self.state["day"]))), None)
        if step == "name" and got.name and got.hour is None:
            got.day = got.service = None  # inside a name, these would be part of the name

        side = None
        if got.day and OPENING.search(text):
            side, got.day = self.opening(), None
        elif asks and not (got.when and COMING.search(text)):
            side = self.look_up()
            if side:
                got.service = None  # "how much is a check-up" is a question, not a choice
        before = {k: self.state.get(k) for k in ("service", "day", "hour", "name", "phone", "between")}
        problem = self.fill()
        changed = before != {k: self.state.get(k) for k in before}
        if side:
            return [dict(side, chips=[]), problem or self.next(self.t["back"])]
        if problem:
            return problem
        if changed:
            fixing = any(
                before[k] is not None and before[k] != self.state.get(k)
                for k in ("service", "day", "hour", "name", "phone")
            )
            self.state.pop("stuck", None)
            return self.next(self.t["changed"] if fixing else self.noted())
        if UPSET.search(text):
            return self.upset()
        if got.any() and (not asks or len(text.split()) <= 4):
            return self.next()  # they repeated something we already have
        if booking.CHANGE.search(text) or step == "confirm" and booking.NO.search(text):
            return self.change(text)
        if "?" in self.raw or asks and len(text.split()) > 2:
            return [dict(self.unknown(), chips=[]), self.next(self.t["back"])]
        if step == "phone" and sum(c.isdigit() for c in text) >= 4:
            return self.prompt("phone", "phone_again")
        if step == "name":
            return self.prompt("name", "name_again")
        if step in ("day", "time", "service"):
            side = self.look_up()
            if side:
                return [dict(side, chips=[]), self.next(self.t["back"])]
        self.state["stuck"] = self.state.get("stuck", 0) + 1
        if step == "service" and self.state["stuck"] > 1:  # don't ask the same thing for ever
            self.state["service"] = "checkup"
            return self.next(self.t["as_checkup"])
        return self.next(self.t["again"])

    def upset(self):
        self.remember(self.raw, asked=True, private=True)
        self.state.pop("number", None)
        return self.call_them("upset")

    def change(self, text):
        """They want to correct something we already have."""
        if text in ("service", "day", "hour", "name", "phone") and self.raw.startswith("/"):
            return self.clear(text)
        names = {
            "service": r"service|treatment|इलाज",
            "day": r"day|date|din|दिन",
            "hour": r"\btime|samay|समय",
            "name": r"name|naam|नाम",
            "phone": r"number|phone|नंबर",
        }
        for key, pattern in names.items():
            if re.search(pattern, text, re.I):
                return self.clear(key)
        chips = [
            chip(self.t[f"c_{'time' if k == 'hour' else k}"], f"/change {k}")
            for k in ("day", "hour", "name", "phone", "service")
            if self.state.get(k) is not None
        ]
        return self.reply("what_change", chips + [chip(self.t["stop"], "/stop")], "booking")

    def clear(self, key):
        """Ask for one detail again."""
        if self.state.get("moving") and key not in ("day", "hour"):
            return self.next()
        for name in (key, "between", *(["hour"] if key == "day" else [])):
            self.state.pop(name, None)
        return self.next()

    def save(self):
        s, day = self.state, booking.date.fromisoformat(self.state["day"])
        try:
            if s["hour"] not in self.slots(day):
                raise sqlite3.IntegrityError
            if s.get("moving"):
                if not self.my_visit(s["moving"]):
                    self.forget()
                    return self.reply("none", [self.book_chip()])
                self.place(
                    "UPDATE appointments SET day=?, hour=?, changed=?, reminded=NULL, confirmed=0, dentist=? WHERE id=? AND session=? AND status='booked'",
                    (s["day"], s["hour"], time.time()),
                    (s["moving"], self.token),
                )
            else:
                if self.too_many():
                    self.forget()
                    return self.reply("limit", [chip(self.t["ask"], "/ask")], "careful")
                # The unique index makes a double booking impossible even if two people confirm together.
                self.place(
                    "INSERT INTO appointments(session,workspace,service,day,hour,name,phone,reason,created,changed,dentist) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        self.token,
                        self.workspace,
                        s["service"],
                        s["day"],
                        s["hour"],
                        s["name"],
                        s["phone"],
                        s.pop("reason", "") if s["service"] == "checkup" else "",
                        time.time(),
                        time.time(),
                    ),
                )
        except sqlite3.IntegrityError:
            s.pop("hour")
            s.pop("between", None)
            return (
                self.prompt("time", "taken")
                if self.slots(day)
                else self.prompt("day", "day_again", asked=self.named(day))
            )
        store.keep_days_off(self.db, self.workspace)
        done = self.reply("moved" if s.get("moving") else "booked", kind="booked", **self.shown())
        s.pop("dentist", None)
        s["again"] = s["phone"]  # "now my wife": same number, unless they say otherwise
        self.forget()
        if self.state.get("also"):
            following = self.state["also"].pop(0)
            when = booking.date.fromisoformat(following["day"]) if following.get("day") else day
            self.got = booking.Details(
                service=following["service"],
                day=when,
                hour=following.get("hour"),
                name=following.get("name"),
                phone=self.state["again"],
            )
            self.text = ""
            return [
                done,
                self.start(self.t["then"].format(service=booking.SERVICES[following["service"]][self.lang].lower())),
            ]
        return done

    def place(self, sql, first, rest=()):
        """Books the first dentist who is free. If somebody takes that place in the same instant, the next one is tried."""
        for who in self.free(booking.date.fromisoformat(self.state["day"])).get(self.state["hour"], []):
            try:
                self.db.execute(sql, (*first, who, *rest))
                self.state["dentist"] = who
                return
            except sqlite3.IntegrityError:
                continue
        raise sqlite3.IntegrityError

    def too_many(self):
        """Stops one person, or a script, from filling the diary."""
        count = self.db.execute(
            """SELECT count(*) FROM appointments WHERE workspace=? AND status='booked' AND day>=? AND (session=? OR phone=?)""",
            (self.workspace, str(booking.now().date()), self.token, self.state["phone"]),
        ).fetchone()[0]
        return count >= MOST_VISITS or bool(self.address) and not store.allow(self.db, f"book:{self.address}", 12, 3600)

    def pain(self):
        """Offer the soonest check-up instead of a lecture."""
        day = next(iter(self.days()), None)
        if self.got.when or not day:
            self.got.service = self.got.service or "checkup"
            return self.start()
        self.forget()
        self.known_phone()
        self.state.update(service="checkup", day=str(day))
        return self.prompt("time", "pain", day=self.named(day))

    def visit_reply(self, key, number=None):
        visit = self.my_visit(number)
        if not visit:
            self.state["question"] = self.t["callback"] if self.raw.startswith("/") else self.raw
            return self.reply("none", [self.book_chip(), chip(self.t["ask"], "/ask")])
        if key == "cancel_which":
            self.state.update(offer="/cancel", cancelling=visit["id"])
            return self.reply(
                key,
                [chip(self.t["cancel_yes"], f"/cancel {visit['id']}"), chip(self.t["keep"], "/keep")],
                "booking",
                **self.shown(visit),
            )
        return self.reply(
            key,
            [chip(self.t["move_it"], f"/move {visit['id']}"), chip(self.t["cancel_it"], f"/drop {visit['id']}")],
            **self.shown(visit),
        )

    def cancel(self, number):
        """Always one particular visit, so pressing an old button twice can't cancel the next one."""
        visit = self.my_visit(number) if number else None
        if not visit:
            return self.visit_reply("mine")
        self.db.execute(
            "UPDATE appointments SET status='cancelled', changed=? WHERE id=? AND session=?",
            (time.time(), visit["id"], self.token),
        )
        store.keep_days_off(self.db, self.workspace)
        return self.reply("cancelled", [self.book_chip()])

    def coming(self, number):
        self.db.execute(
            "UPDATE appointments SET confirmed=1, changed=? WHERE id=? AND session=?", (time.time(), number, self.token)
        )
        return self.reply("coming_done")

    def move(self, number=None):
        visit = self.my_visit(number)
        if not visit:
            return self.visit_reply("mine")
        was = self.shown(visit)
        self.forget()
        self.state.update(
            moving=visit["id"],
            service=visit["service"],
            name=visit["name"],
            phone=visit["phone"],
            old=f"{was['day']}, {was['time']}",
            step="day",
            prefer=visit["dentist"],
        )
        if self.got.hour is not None and not self.got.day:
            self.got.day = booking.date.fromisoformat(visit["day"])  # "move it to 6 pm" means the same day
        if not self.got.when:
            return self.prompt("day", "move_day", **was)
        return self.fill() or self.next()
