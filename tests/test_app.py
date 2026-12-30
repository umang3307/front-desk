import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

os.environ["SAMPLE_DATA"] = "0"
os.environ["DATABASE"] = os.path.join(tempfile.mkdtemp(), "test.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as web  # noqa: E402
import booking  # noqa: E402
import llm  # noqa: E402
import mind  # noqa: E402
import store  # noqa: E402
import telegram  # noqa: E402
import whatsapp  # noqa: E402


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    # A Tuesday, 11:20 in the morning.
    monkeypatch.setattr(booking, "now", lambda: datetime(2027, 3, 9, 11, 20, tzinfo=booking.ZONE))
    with store.connect() as db:
        db.execute("DELETE FROM hits")


@pytest.fixture
def clock(monkeypatch):
    return lambda *when: monkeypatch.setattr(booking, "now", lambda: datetime(*when, tzinfo=booking.ZONE))


class Patient:
    def __init__(self):
        with store.connect() as db:
            db.execute("DELETE FROM hits")  # the limits per address have their own tests
        self.http = web.app.test_client()
        self.head = {"X-Session": self.http.post("/api/session").json["token"]}
        self.seen = 0

    def say(self, text, lang="en"):
        r = self.http.post("/api/messages", json={"text": text, "lang": lang}, headers=self.head)
        assert r.status_code == 200, r.json
        new = self.http.get(f"/api/messages?after={self.seen}", headers=self.head).json["messages"]
        self.seen = new[-1]["id"]
        return [m for m in new if m["role"] == "desk"]

    def press(self, start):
        """Press the button whose command starts like this."""
        log = self.http.get("/api/messages", headers=self.head).json["messages"]
        return self.say(next(c["send"] for m in reversed(log) for c in m.get("chips") or [] if c["send"].startswith(start)))

    def reply(self, answer, share=True):
        gap = self.desk()["gaps"][0]
        return self.http.post(f"/api/gaps/{gap['id']}/answer", json={"answer": answer, "share": share}, headers=self.head)

    def desk(self):
        return self.http.get("/api/desk", headers=self.head).json

    def book(self, name="Asha Verma"):
        for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15", name, "98765 43210"):
            last = self.say(text)[-1]
        return last


def test_answers_with_its_source():
    reply = Patient().say("How much is teeth cleaning?")[0]
    assert "₹900" in reply["text"] and reply["source"]["title"] == "Teeth cleaning"


def test_does_not_guess_then_learns_from_the_team():
    p = Patient()
    assert "rather not guess" in p.say("Do you have parking?")[0]["text"]
    p.say("/ask")
    p.say("+91 98765 43210")
    gap = p.desk()["gaps"][0]
    assert gap["phone"] == "9876543210"
    p.reply("Yes, free behind the building.")
    reply = p.say("is there parking")
    assert reply[0]["kind"] == "team"
    assert reply[1]["text"] == "Yes, free behind the building." and reply[1]["source"]["file"] == "Clinic team"


def test_medical_replies_are_not_reused_for_other_patients():
    p = Patient()
    p.say("Which antibiotic should I take?")
    p.reply("Please come in today.")
    assert "can't advise on medicines" in p.say("Which antibiotic should I take?")[-1]["text"]


def test_booking_from_start_to_finish():
    p = Patient()
    assert "Shall I book it?" in p.book()["text"]
    assert p.desk()["visits"] == []  # nothing is saved before they confirm
    assert "You're booked" in p.say("yes")[0]["text"]
    assert p.desk()["visits"][0]["label"] == "Wednesday, 10 Mar at 3 pm"


def test_booking_in_one_sentence():
    reply = Patient().say("Can I book a cleaning tomorrow at 4 pm?")[0]
    assert "Wednesday, 10 Mar at 4 pm" in reply["text"]


def test_asking_for_a_taken_time_says_so():
    p = Patient()
    for _ in booking.DENTISTS:
        p.book()
        p.say("yes")
    reply = p.say("Can I book a cleaning tomorrow at 3 pm?")[0]
    assert "isn't free" in reply["text"] and "3 pm" not in [c["label"] for c in reply["chips"]]


def test_the_clinic_can_change_a_price_itself():
    p, other = Patient(), Patient()
    put = lambda path, text: p.http.put(path, json={"text": text}, headers=p.head).status_code  # noqa: E731
    assert put("/api/knowledge/en/cleaning", "Teeth cleaning costs ₹1,000.") == 200
    assert p.say("How much is teeth cleaning?")[0]["text"] == "Teeth cleaning costs ₹1,000."
    assert "₹900" in other.say("How much is teeth cleaning?")[0]["text"]
    assert put("/api/knowledge/en/hours", "Always open") == put("/api/knowledge/en/holidays", "Closed on 1 January") == 400 and put("/api/knowledge/en/nope", "x") == 404


def test_one_price_edit_changes_it_everywhere():
    p = Patient()
    put = lambda path, text: p.http.put(path, json={"text": text}, headers=p.head).json  # noqa: E731
    assert len(put("/api/knowledge/en/cleaning", "Teeth cleaning costs ₹1,100 and takes about 40 minutes.")["also"]) == 5
    for ask in ("cleaning price?", "price list", "सफाई का कितना लगेगा"):
        assert "₹1,100" in p.say(ask)[0]["text"] and "₹900" not in p.say(ask)[0]["text"]
    assert p.http.get("/api/prices", headers=p.head).json["cleaning"] == ["₹1,100"]
    put("/api/knowledge/hi/prices", next(s["text"] for s in p.http.get("/api/knowledge", headers=p.head).json["sections"] if s["id"] == "prices" and s["lang"] == "hi").replace("₹7,000", "₹6,500"))
    assert "₹6,500" in p.say("whitening price")[0]["text"] and p.http.get("/api/prices", headers=p.head).json["whitening"] == ["₹6,500"]
    # Two treatments at the same price: only the one that was edited changes.
    put("/api/knowledge/en/consultation", "A check-up costs ₹6,500.")
    put("/api/knowledge/en/consultation", "A check-up costs ₹500.")
    assert "₹6,500" in p.say("whitening price")[0]["text"]


def test_two_visits_in_one_message():
    p = Patient()
    assert "one at a time" in p.say("father for a checkup and me for cleaning, both on wednesday")[0]["text"]
    for text in ("10", "Ramesh", "98230 12345"):
        p.say(text)
    done, following = p.say("yes")
    assert "Check-up" in done["text"] and "teeth cleaning" in following["text"] and "Wednesday" in following["text"]
    p.say("11")
    p.say("Asha")
    p.say("yes")
    assert [(v["service"], v["hour"], v["phone"]) for v in p.desk()["visits"]] == [("Check-up", 10, "9823012345"), ("Teeth cleaning", 11, "9823012345")]


def test_stopping_a_move_keeps_the_visit():
    p = Patient()
    p.book()
    p.say("yes")
    p.say("move my appointment")
    assert "Shall I move" not in p.say("wait do i need to pay anything to cancel")[0]["text"]
    assert "still booked" in p.say("stop")[0]["text"] and len(p.desk()["visits"]) == 1


def test_the_clinic_can_read_its_own_chats_only():
    p, other = Patient(), Patient()
    p.say("Are you open on Sunday?")
    chat = p.desk()["chats"][0]
    log = p.http.get(f"/api/chats/{chat['id']}", headers=p.head).json["messages"]
    assert log[0]["text"] == "Are you open on Sunday?" and log[1]["source"] == "Opening hours"
    assert other.http.get(f"/api/chats/{chat['id']}", headers=other.head).status_code == 404
    assert p.head["X-Session"] not in p.http.get("/api/desk", headers=p.head).text


def test_the_screen_only_reloads_when_something_changed():
    p = Patient()
    rev = p.desk()["rev"]
    again = lambda: p.http.get(f"/api/desk?rev={rev}", headers=p.head).json  # noqa: E731
    assert again()["same"] is True
    p.say("Do you have parking?")
    assert "same" not in again()


def test_sample_week_is_consistent(monkeypatch):
    monkeypatch.setattr(web, "SAMPLES", True)
    p = Patient()
    desk = p.desk()
    assert len(desk["visits"]) > 8 and len(desk["chats"]) == 2 and any(not g["answer"] for g in desk["gaps"])
    assert all(v["hour"] in booking.hours(booking.date.fromisoformat(v["day"])) for v in desk["visits"])
    assert p.http.get("/api/messages", headers=p.head).json["messages"] == []


def test_odd_digits_do_not_break_booking():
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time ²", "٣"):
        p.say(text)


def test_gemini_stops_at_the_daily_limit(monkeypatch):
    monkeypatch.setattr(llm, "DAILY_LIMIT", 0)
    assert llm.ask("rules", {}, {}) is None and llm.last.startswith("paused")


def test_question_in_the_middle_of_a_booking():
    p = Patient()
    p.say("/book")
    p.say("/service cleaning")
    side, back = p.say("Do you take UPI?")
    assert "UPI" in side["text"] and "Which day" in back["text"]


def together(*patients):
    """Puts several patients in the same clinic."""
    with store.connect() as db:
        for p in patients[1:]:
            db.execute("UPDATE sessions SET workspace=? WHERE token=?", (patients[0].head["X-Session"], p.head["X-Session"]))
    return patients


def test_two_people_cannot_take_the_same_time():
    a, b, c = together(Patient(), Patient(), Patient())
    a.book()
    b.book("Ravi")
    c.book("Mina")
    assert "with Dr. Isha Rao" in a.say("yes")[0]["text"] and "with Dr. Kabir Sen" in b.say("yes")[0]["text"]  # two dentists, so two patients at three
    late = c.say("yes")[0]
    assert "just took that time" in late["text"] and "3 pm" not in [x["label"] for x in late["chips"]]


def test_a_patient_can_ask_for_a_dentist():
    p = Patient()
    assert "Dr. Kabir Sen doesn't work" in p.say("check-up on sunday 11 am with dr kabir")[-1]["text"]
    last = p.say("monday 11 am")[-1]
    for text in ("Imran", "91234 56780"):
        last = p.say(text)[-1]
    assert "with Dr. Kabir Sen" in last["text"]
    assert "with Dr. Isha Rao" in p.say("yes but with dr isha")[-1]["text"] and p.desk()["visits"] == []
    p.say("yes")
    assert p.desk()["visits"][0]["dentist"] == "isha"


@pytest.mark.parametrize("text", ["ha pakka", "haan 3 pm is ok", "haan kar do pakka", "yes 3 pm is perfect", "haan book kro", "हाँ बुक करें", "yes please go ahead", "yep, tomorrow at 3 works", "ji haan bilkul"])
def test_every_natural_yes_counts(text):
    p = Patient()
    p.book()
    p.say(text)
    assert len(p.desk()["visits"]) == 1, text


@pytest.mark.parametrize("text", ["yes but at 5", "yes 4 pm", "ok let me ask my husband", "haan lekin ruko", "yes if dr kabir is there", "maybe yes", "haan sochta hoon", "no", "yes? how much is it", "yes on friday", "haan pehle papa se puch lu"])
def test_a_yes_to_something_else_does_not_book(text):
    p = Patient()
    p.book()
    p.say(text)
    assert p.desk()["visits"] == [], text


NOT_A_YES = """ok cancel|yes cancel|please cancel, ok thanks|theek hai cancel kar do|haan cancel kar do|ठीक है रद्द कर दो|हाँ रद्द करें|ok move it|yes at 5|yes friday|yes thursday 11 am|haan kal shaam 6 baje|हाँ शुक्रवार|ok 11 am
yes 11 march|yes dr kabir|yes whitening|yes for Rahul|ok 5|yes 5|yes 5:30|yes 3:30|yes evening|ok morning|yes I am busy that day|yep, i can't make it|yes that's wrong|yes i would like to change the time|yes?|go ahead and cancel|haan rehne do|haan galat hai
haan nai aa paungi|confirm na karo|haan baad me batati hu|haan par husband se baat karungi|हाँ कैंसिल कर दो|हाँ कल बताऊँगा|हाँ पर शाम को|yes 3 am|ok ok wait|hmm|yes tuesday|yes, can you change it to friday?|yes. no wait, is 5 free?|ok i will tell you tomorrow|book it for my sister|yes, is dr kabir free instead?""".replace("\n", "|").split("|")


@pytest.mark.parametrize("ai", [False, True])
def test_nothing_but_a_clear_yes_books(gemini, monkeypatch, ai):
    """The AI is wrong on purpose here: it says "agree" to everything."""
    gemini["reply"] = means("agree")
    if not ai:
        monkeypatch.delenv("GEMINI_API_KEY")
    for text in NOT_A_YES:
        p = Patient()
        p.book()
        p.say(text)
        assert p.desk()["visits"] == [], text


@pytest.mark.parametrize("ai", [False, True])
def test_nothing_but_a_clear_yes_cancels(gemini, monkeypatch, ai):
    if not ai:
        monkeypatch.delenv("GEMINI_API_KEY")
    for text in ("ok move it", "yes move it", "ok book it", "haan book karo", "book it", "dnt cancel my visit", "why would i cancel it", "who said to cancel my visit", "i can't cancel it, right?", "yes i'll come", "haan main aaungi", "हाँ आऊँगी", "go ahead with the visit", "yes friday", "no", "ok let me think"):
        p = Patient()
        p.book()
        p.say("yes")
        gemini["reply"] = means("cancel")
        assert "Shall I cancel" in p.say("cancel my visit")[-1]["text"]
        gemini["reply"] = means("agree")
        p.say(text)
        assert len(p.desk()["visits"]) == 1, text
    for text in ("yes", "haan cancel kar do", "ok cancel it please", "रद्द कर दो", "cancel my appointment", "yes cancel the cleaning tomorrow at 3 pm"):
        p = Patient()
        p.book()
        p.say("yes")
        p.say("/drop " + str(p.desk()["visits"][0]["id"]))
        p.say(text)
        assert p.desk()["visits"] == [], text


@pytest.mark.parametrize("ai", [False, True])
def test_a_yes_after_the_clinic_writes_answers_the_clinic(gemini, monkeypatch, ai):
    gemini["reply"] = means("cancel")
    if not ai:
        monkeypatch.delenv("GEMINI_API_KEY")
    for text, confirmed in (("yes", 1), ("haan aaungi", 1), ("yes i'll be there", 1), ("ok", 1), ("हाँ", 1), ("yes at 5", 0), ("no", 0)):
        p = Patient()
        p.book()
        p.say("yes")
        visit = p.desk()["visits"][0]["id"]
        p.say("cancel my visit")  # left unanswered
        assert p.http.post(f"/api/visits/{visit}/remind", headers=p.head).status_code == 200
        gemini["reply"] = means("agree")
        p.say(text)
        visits = p.desk()["visits"]
        assert len(visits) == 1 and visits[0]["confirmed"] is bool(confirmed), text
        gemini["reply"] = means("cancel")
    p = Patient()
    p.book()
    p.say("yes")
    visit = p.desk()["visits"][0]["id"]
    p.say("cancel my visit")
    p.http.put(f"/api/visits/{visit}", json={"day": "2027-03-11", "hour": 12, "dentist": "isha"}, headers=p.head)
    gemini["reply"] = means("agree")
    p.say("ok")
    assert len(p.desk()["visits"]) == 1
    p.book("Ravi")
    p.say("is there parking, my car is big")  # a question for reception, in the middle of a booking
    q = [g for g in p.desk()["gaps"] if g["answer"] is None]
    if q:
        p.http.post(f"/api/gaps/{q[0]['id']}/answer", json={"answer": "Yes, behind the building", "share": False}, headers=p.head)
        p.say("ok")
        assert len(p.desk()["visits"]) == 1


def test_a_closed_question_can_be_asked_again():
    p = Patient()
    p.say("do you have parking?")
    gap = p.desk()["gaps"][0]["id"]
    p.http.post(f"/api/gaps/{gap}/done", headers=p.head)
    p.press("/ask")
    p.say("98765 43210")
    waiting = [g for g in p.desk()["gaps"] if g["answer"] is None and g["asked"]]
    assert len(waiting) == 1 and "parking" in waiting[0]["question"] and waiting[0]["phone"]


def test_a_yes_with_a_question_books_and_answers(gemini):
    p = Patient()
    p.book()
    gemini["reply"] = means("agree", "Teeth cleaning takes about 40 minutes.", ["cleaning"])
    first, second = p.say("yes pls. how long will it take? she is nervous")
    assert "40 minutes" in first["text"] and "You're booked" in second["text"] and len(p.desk()["visits"]) == 1


def test_reception_adds_blocks_moves_and_cancels():
    p = Patient()
    put = {"day": "2027-03-10", "hour": 11, "dentist": "isha"}
    send = lambda path, body, method="post": getattr(p.http, method)(path, json=body, headers=p.head)  # noqa: E731
    assert send("/api/visits", {**put, "name": "Walk In", "service": "checkup", "phone": "98765 43210"}).status_code == 201
    assert send("/api/visits", {**put, "name": "Second", "service": "checkup"}).status_code == 409
    assert send("/api/visits", {**put, "dentist": "kabir", "block": True, "name": "Lunch"}).status_code == 201
    chips = [c["label"] for c in p.say("check-up tomorrow")[-1]["chips"]]
    assert "11 am" not in chips and "10 am" in chips
    for bad in ({"day": "2027-03-14", "dentist": "kabir"}, {"hour": 22}, {"hour": "11"}, {"hour": True}, {"day": "x"}, {"day": "2026-01-01"}, {"dentist": "nobody"}, {"day": "2027-08-15"}):
        assert send("/api/visits", {**put, "hour": 12, "name": "A", "service": "checkup", **bad}).status_code == 400, bad
    for bad in ({"name": ""}, {"name": 5}, {"service": "x"}, {"phone": "<b>"}):
        assert send("/api/visits", {**put, "hour": 12, "name": "A", "service": "checkup", **bad}).status_code == 400, bad
    p.say("/stop")
    p.book()
    p.say("yes")
    mine = next(v for v in p.desk()["visits"] if v["source"] == "chat")
    moved = send(f"/api/visits/{mine['id']}", {**put, "hour": 16}, "put")
    assert moved.json == {"ok": True, "told": True, "web": True}
    assert "moved your visit. It's now Teeth cleaning with Dr. Isha Rao on Wednesday, 10 Mar at 4 pm" in p.say("when is my appointment")[0]["text"] + json.dumps(p.http.get("/api/messages", headers=p.head).json, ensure_ascii=False)
    assert send(f"/api/visits/{mine['id']}", {**put}, "put").status_code == 409
    assert p.http.delete(f"/api/visits/{mine['id']}", headers=p.head).json["told"] is True
    other = Patient()
    walk_in = p.desk()["visits"][0]["id"]
    assert other.http.delete(f"/api/visits/{walk_in}", headers=other.head).status_code == 404 and send(f"/api/visits/{walk_in}", {**put, "hour": 17}, "put").json["told"] is False


@pytest.mark.parametrize("text", ["sorry 6 baje kar sakte hain?", "sorry can we do 6 pm instead", "6 baje ho sakta hai kya"])
def test_moving_in_passing(text):
    p = Patient()
    p.book()
    p.say("yes")
    assert "6" in p.say(text)[-1]["text"] and p.press("/yes")[0]["text"] and p.desk()["visits"][0]["hour"] == 18


def test_reminders(clock):
    p = Patient()
    p.book()
    p.say("yes")
    visit = p.desk()["visits"][0]["id"]
    web.remind_due()
    assert not p.desk()["visits"][0]["reminded"]  # booked a moment ago
    with store.connect() as db:
        db.execute("UPDATE appointments SET created=created-20000, changed=changed-20000")
    clock(2027, 3, 9, 21)
    web.remind_due()
    assert not p.desk()["visits"][0]["reminded"]  # not at night
    clock(2027, 3, 10, 9)
    web.remind_due()
    web.remind_due()
    log = p.http.get("/api/messages", headers=p.head).json["messages"]
    assert sum("reminder of your visit" in m["text"] for m in log) == 1 and p.http.post(f"/api/visits/{visit}/remind", headers=p.head).status_code == 400
    p.seen = log[-1]["id"]
    assert "see you then" in p.press("/coming")[0]["text"] and p.desk()["visits"][0]["confirmed"]
    assert "Shall I cancel" in p.press("/drop")[0]["text"]
    assert Patient().http.post(f"/api/visits/{visit}/remind", headers=Patient().head).status_code == 404


def test_an_emergency_and_a_worried_question_reach_reception(gemini):
    p = Patient()
    p.say("papa can't breathe and his face is swelling")
    gap = p.desk()["gaps"][0]
    assert gap["urgent"] and gap["asked"] and gap["private"]
    assert p.http.post(f"/api/gaps/{gap['id']}/done", headers=p.head).status_code == 200 and p.desk()["gaps"][0]["answer"] == ""
    q = Patient()
    gemini["reply"] = means("pain", unanswered=["Is it serious?"])
    text = q.say("she fell n her front tooth is shaking, is it serious??")[-1]["text"]
    gap = q.desk()["gaps"][0]
    assert "only the dentist can say" in text and "Is it serious" not in text and gap["private"] and gap["asked"] and gap["question"].startswith("she fell")
    q.reply("Please come today", share=True)
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM taught WHERE workspace=?", (q.head["X-Session"],)).fetchone()


def test_a_price_is_given_next_to_a_medical_question(gemini):
    gemini["reply"] = means("medical_advice", "Teeth cleaning costs ₹900.", ["cleaning"])
    text = Patient().say("mother has sugar, is cleaning safe for her and how much is it")[0]["text"]
    assert "can't advise" in text and "₹900" in text


def test_several_open_questions_are_all_passed_on(gemini):
    p = Patient()
    gemini["reply"] = means("question", "You can pay by UPI, card or cash.", ["payment"], unanswered=["Do you take Sodexo?", "Is there parking?"])
    gemini["reply"]["evidence"] = ["You can pay by UPI, card or cash."]
    text = p.say("do u take sodexo or card, and is there parking")[0]["text"]
    assert "card" in text and "Sodexo" in text and "parking" in text and p.desk()["gaps"][0]["question"] == "do u take sodexo or card, and is there parking"


def test_after_work_offers_another_evening():
    a = Patient()
    for hour in (16, 17, 18):
        for dentist in booking.DENTISTS:
            assert a.http.post("/api/visits", json={"day": "2027-03-10", "hour": hour, "dentist": dentist, "block": True}, headers=a.head).status_code == 201
    reply = a.say("check-up tomorrow evening")[-1]
    assert "These days have something" in reply["text"] and reply["chips"][0]["label"].startswith("Tuesday, 9 Mar")


def test_past_times_and_closed_hours_are_not_offered():
    p = Patient()
    p.say("/book")
    p.say("/service checkup")
    today = [c["label"] for c in p.say("today")[0]["chips"]]
    assert today[0] == "12 pm" and "6 pm" in today and "7 pm" not in today
    assert booking.open_slots(booking.date(2027, 3, 14), set()) == [10, 11, 12, 13]  # Sunday


def test_bad_phone_is_refused():
    p = Patient()
    p.book()
    q = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15", "Asha"):
        q.say(text)
    assert "10 digits" in q.say("12345 67890")[0]["text"]


def test_emergency_interrupts_everything():
    p = Patient()
    p.say("/book")
    assert "112" in p.say("my face is swollen and I can't breathe")[0]["text"]


@pytest.mark.parametrize("text,expected", [
    ("who are you", "chat assistant"), ("are you a bot?", "not a person"), ("price list", "₹35,000"), ("How much does it cost?", "₹35,000"),
    ("what services do you offer", "₹35,000"), ("thank you so much", "welcome"), ("bye", "Take care"), ("???", "another way"),
    ("I have pain", "sorry to hear that"), ("I want to talk to a human", "tell me your number")])
def test_what_people_type_first(text, expected):
    assert expected in Patient().say(text)[0]["text"]


def test_patient_can_cancel_only_their_own_visit():
    p, other = Patient(), Patient()
    p.book()
    p.say("yes")
    assert "Shall I cancel" not in other.say("cancel my appointment")[0]["text"]
    assert "Wednesday, 10 Mar" in p.say("cancel my appointment")[0]["text"] and len(p.desk()["visits"]) == 1
    p.press("/cancel")
    assert p.desk()["visits"] == []


@pytest.mark.parametrize("ask,yes", [("cancel my appointment", "yes"), ("i cant make it on wednesday", "ok"), ("मेरी अपॉइंटमेंट कैंसल कर दो", "हाँ")])
def test_cancelling_by_typing(ask, yes):
    p = Patient()
    p.book()
    p.say("yes")
    p.say(ask)
    assert len(p.desk()["visits"]) == 1
    p.say(yes)
    assert p.desk()["visits"] == []


@pytest.mark.parametrize("text", ["no, don't cancel", "never mind", "leave it", "ok wait", "नहीं, रद्द मत करो", "no", "ok let me think"])
def test_anything_but_a_clear_yes_keeps_the_visit(text):
    p = Patient()
    p.book()
    p.say("yes")
    p.say("cancel my appointment")
    p.say(text)
    assert len(p.desk()["visits"]) == 1


@pytest.mark.parametrize("text", ["ok let me ask my husband", "ok not now", "sure, but not on that day", "ji nahi", "हो नहीं पाएगा", "yes?", "maybe", "ok wait"])
def test_a_hedged_reply_books_nothing(text):
    p = Patient()
    p.book()
    p.say(text)
    assert p.desk()["visits"] == []


@pytest.mark.parametrize("text", ["yes", "ok", "ya go ahead", "yes please book it", "haan ji", "theek hai kar do", "हाँ बुक कर दीजिए", "Yes!!", "perfect, thanks, yes"])
def test_a_clear_yes_books(text):
    p = Patient()
    p.book()
    p.say(text)
    assert len(p.desk()["visits"]) == 1


def test_old_buttons_do_nothing_new():
    p = Patient()
    for hour in (15, 16):
        for text in ("/book", "/service cleaning", "/day 2027-03-10", f"/time {hour}", "Asha", "98765 43210"):
            last = p.say(text)[-1]
        p.say("/yes")  # a button from some other booking
        assert "Shall I book it" in last["text"] and len(p.desk()["visits"]) == hour - 15
        p.press("/yes ")
    p.say("cancel my appointment")
    button = p.say("cancel my appointment")[0]["chips"][0]["send"]
    p.say(button)
    p.say(button)  # tapped twice
    assert len(p.desk()["visits"]) == 1
    assert "still booked" not in Patient().say("/keep")[0]["text"] and "sent" not in Patient().say("/here")[0]["text"]


def test_personal_replies_stay_personal():
    p = Patient()
    p.say("my whitening was ridiculous, i want a refund")
    p.reply("Sorry Ravi, we will refund your ₹7,000 tomorrow.")
    p.say("is my crown ready")
    p.reply("Yes Farida, your crown is ready.")
    p.say("do you have wifi")
    p.reply("Yes, ask at the desk.", share=False)
    assert p.http.get("/api/knowledge", headers=p.head).json["taught"] == []
    p.say("is there parking")
    p.reply("Behind the building.")
    taught = p.http.get("/api/knowledge", headers=p.head).json["taught"]
    assert len(taught) == 1 and p.http.delete(f"/api/taught/{taught[0]['id']}", headers=p.head).status_code == 200
    assert "rather" in p.say("is there parking")[0]["text"] or "team" in p.say("is there parking")[0]["text"]


def test_moving_changes_only_the_time():
    p = Patient()
    p.book()
    p.say("yes")
    p.say("move my appointment")
    p.say("/change service")
    p.say("friday 5pm")
    p.say("yes")
    visit = p.desk()["visits"][0]
    assert (visit["label"], visit["service"], visit["name"]) == ("Friday, 12 Mar at 5 pm", "Teeth cleaning", "Asha Verma")


def test_open_right_now(monkeypatch):
    monkeypatch.setattr(booking, "now", lambda: datetime(2027, 3, 9, 2, 0, tzinfo=booking.ZONE))
    assert "Not at 2 am" in Patient().say("are you open right now?")[0]["text"]


def test_password_guesses_count_per_ipv6_block(monkeypatch):
    monkeypatch.setenv("BEHIND_PROXY", "1")
    with web.app.test_request_context(headers={"CF-Connecting-IP": "2001:db8:1:2:aaaa::1"}):
        first = web.visitor()
    with web.app.test_request_context(headers={"CF-Connecting-IP": "2001:db8:1:2:bbbb::9"}):
        assert web.visitor() == first == "2001:db8:1:2::/64"


def test_hindi():
    p = Patient()
    assert "₹900" in p.say("सफाई का खर्च कितना है?")[0]["text"]
    assert "किसलिए" in Patient().say("मुझे अपॉइंटमेंट बुक करना है")[0]["text"]


def test_visitors_cannot_see_each_other():
    a, b = Patient(), Patient()
    a.book()
    a.say("yes")
    visit = a.desk()["visits"][0]["id"]
    assert b.desk()["visits"] == []
    assert b.http.delete(f"/api/visits/{visit}", headers=b.head).status_code == 404
    assert a.http.get("/api/desk").status_code == 401


def test_bad_input():
    p = Patient()
    for body in ({}, {"text": ""}, {"text": 5}, {"text": "x" * 501}, []):
        assert p.http.post("/api/messages", json=body, headers=p.head).status_code == 400


def test_rate_limit():
    p = Patient()
    codes = [p.http.post("/api/messages", json={"text": "hi"}, headers=p.head).status_code for _ in range(21)]
    assert codes[-1] == 429 and codes[:20] == [200] * 20


def test_guessing_the_password_locks_even_the_right_one(monkeypatch):
    monkeypatch.setattr(web, "LIVE", True)
    monkeypatch.setattr(web, "OWNER_PASSWORD", "correct horse")
    http = web.app.test_client()
    codes = [http.get("/api/desk", headers={"X-Owner-Password": f"guess{i}"}).status_code for i in range(12)]
    assert codes == [401] * 10 + [429] * 2
    assert http.get("/api/desk", headers={"X-Owner-Password": "correct horse"}).status_code == 429


def test_unreadable_input_is_refused_not_crashed():
    p = Patient()
    for body in (b'{"text": "\\ud800"}', b'{"text": "hi", "label": "\\ud800"}', b"[" * 15000):
        assert p.http.post("/api/messages", data=body, headers={**p.head, "Content-Type": "application/json"}).status_code == 400
    assert p.http.get("/api/chats/99999999999999999999", headers=p.head).status_code in (400, 404)


def test_two_staff_answering_together_sends_one_reply():
    p = Patient()
    p.say("Do you have parking?")
    gap = p.desk()["gaps"][0]["id"]
    codes = []
    crowd = [threading.Thread(target=lambda: codes.append(web.app.test_client().post(f"/api/gaps/{gap}/answer", json={"answer": "Yes"}, headers=p.head).status_code)) for _ in range(6)]
    [t.start() for t in crowd]
    [t.join() for t in crowd]
    assert sorted(codes) == [200] + [400] * 5


def test_one_patients_words_are_not_shown_to_another(monkeypatch):
    p = Patient()
    p.say("I am Rahul Verma, is there parking?")
    p.reply("Yes, behind the building.")
    assert "Rahul" not in json.dumps(p.say("parking?")[-1])


def test_a_booking_left_overnight_is_not_saved_in_the_past(monkeypatch):
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-09", "/time 18", "Asha", "98765 43210"):
        p.say(text)
    monkeypatch.setattr(booking, "now", lambda: datetime(2027, 3, 10, 9, 0, tzinfo=booking.ZONE))
    assert "nothing free" in p.say("yes")[0]["text"] and p.desk()["visits"] == []


def test_one_phone_number_cannot_fill_the_diary():
    p = Patient()
    for hour in (10, 11, 12, 13, 14):
        for text in ("/book", "/service cleaning", "/day 2027-03-10", f"/time {hour}", "Asha", "98765 43210"):
            p.say(text)
        with store.connect() as db:
            db.execute("DELETE FROM hits")
        last = p.say("yes")[0]["text"]
    assert "already four visits" in last and len(p.desk()["visits"]) == 4


# -- the way people really write ---------------------------------------------------

@pytest.mark.parametrize("lines,expected", [
    (["i want to come tomorow evening for cleaning"], "Wednesday, 10 Mar"),
    (["mujhe kal 5 baje aana hai cleaning ke liye"], "Wednesday, 10 Mar, shaam 5 baje"),
    (["book cleaning for tomorrow 5pm my name is Priya Kale 9823012345"], "Priya Kale, 9823012345"),
    (["किती पैसे लागतील?"], "₹900"), (["रविवारी दवाखाना चालू असतो का"], "हाँ"), (["udya sakali yeu ka"], "Wednesday, 10 Mar"), (["patta sanga na"], "Lake View"),
    (["had tooth removed yesterday n still bleeding a lot"], "112"), (["mujhe sugar hai kya root canal safe hai"], "salah nahi"),
    (["bhai daant me bahut dard ho raha hai kal se"], "aaj"), (["filling next tuesday 4pm"], "16 Mar at 4 pm"), (["can i bring my 2 yr old"], "from age 3"),
    (["do you do invisalign and is there any discount for students, also are you open on 31st dec evening?"], "₹90,000"),
    (["i waited 50 min last time and nobody even said sorry"], "sorry about that"), (["क्या आप नकली दाँत बनाते हैं?"], "समझ"),
    (["cleaning tomorrow 5pm, Asha Verma 98765 43210"], "Asha Verma, 9876543210"), (["cleaning tomorrow 5pm, call 98765 43210"], "What name"),
    (["how much for cleaning and do u have parking"], "₹900"), (["how much for cleaning and do u have parking"], "do you have parking"),
    (["my son 4 yrs knocked out his front tooth playing, its bleeding little"], "needs a dentist right away"), (["ठीक है रविवार को 12 बजे"], "12 बजे"),
    (["दांत साफ करवाने के कितने पैसे लगते हैं संडे को खुला है क्या"], "₹900"), (["meri beti 6 saal ki hai uske daant me keeda hai kab la sakte hai"], "Kaunsa din"),
    (["kal subah 11 baje"], "subah 11 baje"), (["kal shaam ko aa jau?"], "10 Mar"), (["how mch for teeth cleening n do u take gpay"], "₹900"), (["how mch for teeth cleening n do u take gpay"], "UPI"),
    (["wheelchair access? he cant climb stairs"], "lift"), (["do you treat 2 year olds"], "from age 3"), (["पता बताइए"], "लेक व्यू"), (["address kya hai bhai"], "pehli manzil"),
    (["do you remove wisdom teeth and is it done under general anaesthesia"], "rather"), (["cleaning tomorrow", "11 is booked? ok 10 then"], "10 am"),
    (["cleaning tomorrow 10am", "Asha 9823012345", "let me ask my husband"], "No rush"),
    (["cleaning tomorrow 2pm", "Tara 9823012345", "wait make it 3"], "at 3 pm"), (["cleaning", "yes"], "Which day"), (["whats ur number"], "020 0000 0142"),
    (["my gum swollen since 2 days"], "first free times"), (["my appointment was at 4 but nobody there"], "sorry about that"), (["sry wrong chat"], "No problem"),
    (["what about whitening", "how long does it take"], "60 minutes"), (["bhaiya root canal ka kitna lagega"], "₹4,500"),
    (["and for my son? hes 6"], "from age 3"), (["my tooth is killing me since last night cant sleep"], "today"),
    (["kal subah khula hai?"], "Haan, kal"), (["are you open on new years day"], "Yes, we're open"),
    (["are you open on 26 january"], "closed"), (["are you open at 8pm tomorrow"], "Not at 8 pm"),
    (["dr kabir available on sunday?"], "not on Sundays"), (["do you take star health insurance"], "itemised bill"),
    (["दात साफ करायला किती खर्च येतो?"], "₹900"), (["रविवारी उघडे असते का?"], "हाँ"), (["सफाई का खर्च कितना है?"], "₹900"),
    (["i want braces, can i come saturday 11am"], "starts with a check-up"), (["can i come now"], "What is the visit for"),
    (["Can I come at 8 in the evening?"], "aren't open at 8 pm"), (["will i get whatsapp message"], "stays in the chat"),
    (["/book", "wait how much is a checkup first"], "₹400"), (["what time is my appointment"], "can't see a visit"),
])
def test_ordinary_messages(lines, expected):
    p = Patient()
    replies = [p.say(line) for line in lines][-1]
    assert expected in " ".join(r["text"] for r in replies)


def test_wrong_answers_are_not_taken_as_details():
    p = Patient()
    p.say("cleaning tomorrow")
    assert "didn't get that" in p.say("12345")[0]["text"]
    assert "What name" in p.say("5")[0]["text"]
    for text in ("yes", "book it", "ok"):
        assert "just the patient's name" in p.say(text)[0]["text"]
    assert "at 6 pm" in p.say("6 pm")[0]["text"]  # changed their mind
    assert "Priya Kale, 9823012345" in p.say("Priya Kale 9823012345")[0]["text"]


@pytest.mark.parametrize("lines,expected", [
    (["2 baje free ho?", "kitna time lagta hai cleaning me", "ok book kar do"], "Which day"),
    (["how much is whitening", "/book"], "Whitening, noted"), (["I need to see a dentist asap"], "Check-up, noted"),
    (["/book", "blah", "blah blah"], "put it down as a check-up"), (["my braces broke"], "first free times"),
    (["do u do botox", "how much"], "clinic's notes"), (["this is ridiculous"], "What number should they call"),
    (["i cant come tomorrow"], "can't see a visit"), (["what is the cost of cleaning, whitening and a filling?"], "₹7,000"),
])
def test_longer_chats(lines, expected):
    p = Patient()
    assert expected in " ".join(r["text"] for r in [p.say(line) for line in lines][-1])


def test_patient_can_move_their_visit():
    p = Patient()
    p.book()
    p.say("yes")
    assert "To Friday, 12 Mar at 5 pm" in p.say("reschedule my appointment to friday 5pm")[0]["text"]
    assert p.desk()["visits"][0]["label"] == "Wednesday, 10 Mar at 3 pm"  # not until they confirm
    p.say("yes")
    assert [v["label"] for v in p.desk()["visits"]] == ["Friday, 12 Mar at 5 pm"]


@pytest.mark.parametrize("text", ["sorry can we do 6 pm instead", "make it 6pm", "can you make it 6 instead", "6 baje kar do pls instead"])
def test_changing_ones_mind_after_booking(text):
    p = Patient()
    p.book()
    p.say("yes")
    assert "Wednesday, 10 Mar at 6 pm" in p.say(text)[0]["text"]


def test_only_real_questions_reach_the_clinic():
    p = Patient()
    for text in ("yes", "5pm", "Rahul Deshmukh", "98230 12345", "hmm"):
        p.say(text)
    assert p.desk()["gaps"] == []


def test_closed_days_match_the_holidays_page():
    text = next(s.body for s in web.assistant.DOCUMENTS["en"] if s.id == "holidays")
    months = {1: "January", 8: "August", 10: "October"}
    assert all(f"{day} {months[month]}" in text and not booking.hours(booking.date(2027, month, day)) for month, day in booking.CLOSED)


def test_live_mode_needs_the_password(monkeypatch):
    monkeypatch.setattr(web, "LIVE", True)
    monkeypatch.setattr(web, "OWNER_PASSWORD", "correct horse")
    p = Patient()
    assert p.http.get("/api/desk", headers=p.head).status_code == 401
    assert p.http.get("/api/desk", headers={"X-Owner-Password": "correct horse"}).status_code == 200


def test_documents_and_booking_hours_agree():
    text = next(s.body for s in web.assistant.DOCUMENTS["en"] if s.id == "hours")
    monday, sunday = booking.hours(booking.date(2027, 3, 8)), booking.hours(booking.date(2027, 3, 14))
    assert f"{monday.start} am to {monday.stop - 12} pm" in text and f"{sunday.start} am to {sunday.stop - 12} pm" in text


# -- the AI step, against a stand-in for Gemini ---------------------------------

@pytest.fixture
def gemini(monkeypatch):
    calls = {}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            calls["path"], calls["key"] = self.path, self.headers["x-goog-api-key"]
            calls["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            time.sleep(calls.get("delay", 0))
            data = json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(calls["reply"])}]}}]}).encode()
            self.send_response(calls.get("status", 200))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm, "BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(llm, "used", {"day": None, "count": 0, "by": llm.Counter()})
    monkeypatch.setattr(llm, "EACH", 500)
    yield calls
    server.shutdown()


def means(intent, answer="", sources=(), language="en", unanswered=(), detail=None, visits=()):
    return {"intent": intent, "answer": answer, "sources": list(sources), "language": language, "unanswered": list(unanswered), "detail": detail, "visits": list(visits),
            "evidence": ["Teeth cleaning costs ₹900 and takes about 40 minutes.", "Daanton ki safai (cleaning) ₹900 ki hai aur lagbhag 40 minute lagte hain."]}


def test_ai_answer_is_used_when_it_checks_out(gemini):
    gemini["reply"] = means("question", "It's ₹900 and takes 40 minutes.", ["cleaning"])
    assert Patient().say("How much is cleaning?")[0]["text"] == "It's ₹900 and takes 40 minutes."
    assert gemini["key"] == "test-key" and gemini["path"].endswith(":generateContent")
    sent = json.loads(gemini["body"]["contents"][0]["parts"][0]["text"])
    assert "2027-03-10 Wednesday tomorrow: open 10 am to 7 pm" in sent["calendar"] and sent["message"] == "How much is cleaning?"


def test_ai_answers_must_be_true_of_the_page():
    pages = {s.id: s for s in web.assistant.DOCUMENTS["en"]}
    check = lambda text, *ids, days=(): web.assistant.safety.untrue(text, [pages[i] for i in ids], days)  # noqa: E731
    for text, ids in (("Teeth cleaning costs ₹900 and takes 40 minutes. Whitening is ₹7,000.", ("cleaning", "whitening")), ("Cleaning ₹900 hai aur whitening ₹7,000 hai.", ("prices",)),
                      ("Metal braces ₹35,000 se shuru hote hain aur clear aligners ₹90,000 se.", ("braces",)), ("दात साफ करायला ९०० रुपये लागतात.", ("cleaning",)), ("It's ₹900.", ("cleaning",))):
        assert not check(text, *ids), text
    assert not check("Yes, tomorrow, 10 March, we're open 10 am to 7 pm.", "hours", days=["2027-03-09 Tuesday today: open 10 am to 7 pm", "2027-03-10 Wednesday tomorrow: open 10 am to 7 pm"])
    for lie, ids in (("Cleaning is ₹7,000 and whitening is ₹900.", ("cleaning", "whitening")), ("Clear aligners start at ₹35,000.", ("braces",)), ("Cleaning costs ₹40.", ("cleaning",)),
                     ("Cleaning is free!", ("cleaning",)), ("क्लीनिंग मुफ़्त है", ("cleaning",)), ("It takes 900 minutes", ("cleaning",)), ("Your visit is booked.", ("hours",)), ("Aapki booking ho gayi", ("hours",)),
                     ("Take a painkiller before you come.", ("cleaning",)), ("Whitening ₹900 mein ho jayega", ("prices",)), ("We give a 10% discount", ("prices",))):
        assert check(lie, *ids), lie


@pytest.mark.parametrize("bad", [means("question", "It's only ₹10!", ["cleaning"]), means("question", "It's ₹900.", ["made-up"]), means("dance"), {"nonsense": 1}, [1]])
def test_bad_ai_answers_never_reach_the_patient(gemini, bad):
    gemini["reply"] = bad
    text = Patient().say("How much is cleaning?")[0]["text"]
    assert "₹10!" not in text and ("₹900" in text or "rephrase" in text or "follow" in text)


def test_ai_understands_and_the_code_books(gemini):
    p = Patient()
    gemini["reply"] = means("book", "Teeth cleaning is ₹900.", ["cleaning"], visits=[{"service": "cleaning", "date": "2027-03-11", "hour": 17, "name": "Ravi"}, {"service": "checkup", "date": "2027-03-12", "hour": 10}])
    answer, ask = p.say("kitna lagega bhai chakachak karwana hai, aur mummy ko bhi dikhana hai")
    assert "₹900" in answer["text"] and "Thursday, 11 Mar, shaam 5 baje" in ask["text"] and "kis naam" in ask["text"]  # Ravi was never mentioned, so it isn't used
    for text in ("Asha", "98765 43210"):
        p.say(text)
    gemini["reply"] = means("agree", language="hl")
    assert "“haan”" in p.say("chalega na bhidu")[0]["text"] and p.desk()["visits"] == []  # the AI thinks it's a yes; only a clear one books
    done, following = p.say("haan")
    assert "Aapki booking ho gayi" in done["text"] and "Friday, 12 Mar, subah 10 baje" in following["text"]


def test_ai_cannot_cancel_either(gemini):
    p = Patient()
    p.book()
    p.say("yes")
    gemini["reply"] = means("cancel")
    assert "cancel kar doon" in p.say("rehne do yaar nahi aa paunga")[0]["text"]
    gemini["reply"] = means("agree")
    p.say("hmm chalo jane do")
    assert len(p.desk()["visits"]) == 1
    gemini["reply"] = means("refuse")
    assert "visit book hai" in p.say("arre nahi nahi")[0]["text"] and len(p.desk()["visits"]) == 1


def test_ai_dates_are_checked(gemini):
    p = Patient()
    gemini["reply"] = means("book", visits=[{"service": "filling", "date": "2026-03-15", "hour": 16}])  # a year out
    assert "Monday, 15 Mar at 4 pm" in p.say("filling on monday 4pm pls")[-1]["text"]
    gemini["reply"] = means("book", visits=[{"service": "filling", "date": "2027-13-45", "hour": 99, "earliest": "x"}])
    assert Patient().say("hmm filling sometime")[-1]["kind"] == "booking"


def test_ai_unanswered_questions_go_to_the_team(gemini):
    p = Patient()
    gemini["reply"] = means("question", "Cleaning is ₹900.", ["cleaning"], unanswered=["Do you have parking?"])
    reply = p.say("cleaning how much n parking?")[0]
    assert "₹900" in reply["text"] and "“Do you have parking?”" in reply["text"] and p.desk()["gaps"][0]["question"] == "Do you have parking?"
    gemini["reply"] = means("medical_advice", "Take ibuprofen.", ["cleaning"])
    assert "can't advise on medicines" in p.say("what tablet for the ache")[0]["text"]


def test_answers_the_page_does_not_support_are_dropped(gemini):
    """Each comes with a real sentence as proof, because that alone proves nothing."""
    pages = {s.id: s.body for s in web.assistant.DOCUMENTS["en"]}
    first = lambda i, n=0: re.split(r"(?<=[.])\s", pages[i])[n]  # noqa: E731
    for page, line, lie in (
            ("cleaning", 0, "Cleaning costs five hundred rupees."), ("cleaning", 0, "Cleaning ke liye paanch sau rupaye lagenge."), ("cleaning", 0, "Yes, cleaning for 500 is fine."), ("cleaning", 0, "Cleaning costs 500."), ("hours", 0, "Your slot is held for Friday."),
            ("hours", 0, "I have reserved Friday for you."), ("hours", 0, "Your appointment is fixed for Friday."), ("hours", 0, "Aapki booking pakki hai."), ("cleaning", 0, "We can lower the price for students."), ("cleaning", 0, "There is a special offer this week."),
            ("cleaning", 0, "Take a Combiflam and a Crocin at night."), ("cleaning", 0, "Apply clove oil until then."), ("root-canal", 0, "You don't need a root canal, it will heal on its own."), ("cleaning", 0, "Cleaning is fine during pregnancy."),
            ("crowns", 2, "Yes, we place implants here."), ("dentists", 2, "Yes, Dr. Kabir Sen is here on Sundays too."), ("hours", 0, "Today we are open until 2 pm."), ("children", 0, "We see children from age 2.")):
        gemini["reply"] = {**means("question", lie, [page]), "evidence": [first(page, line)]}
        said = " ".join(r["text"] for r in Patient().say("cleaning for 500? can i come, tell me about it"))
        assert lie.rstrip(".") not in said, lie


def test_ai_must_show_the_sentence_it_relied_on(gemini):
    for proof in ([], ["Sundays cost nothing extra."], ["a"], [5]):
        gemini["reply"] = {**means("question", "Yes, we use the newest machines.", ["cleaning"]), "evidence": proof}
        assert "newest" not in Patient().say("do you use new machines for cleaning?")[0]["text"], proof


def test_no_shape_of_ai_answer_can_break_a_chat(gemini):
    junk = [None, 0, -1, 1e99, "", "x" * 5000, [], [[]], {}, {"a": 1}, True, ["cleaning"], [{"service": ["x"], "date": 5, "hour": "9", "name": {}, "dentist": []}], [None, 5]]
    for key in means("question"):
        for value in junk:
            gemini["reply"] = {**means("book", "It's ₹900.", ["cleaning"], visits=[{"service": "cleaning"}]), key: value}
            texts = [r["text"] for r in Patient().say("How much is cleaning?")]
            assert texts and all(isinstance(x, str) and 0 < len(x) < 1500 for x in texts), (key, value)


def test_small_talk_is_friendly_but_never_the_ais_own_words(gemini):
    from words import MOODS
    p, seen = Patient(), []
    for mood in ("food", "food", "joking", "rude", "news", "made-up", ["x"]):
        gemini["reply"] = {**means("off_topic", "Everything is on the house, your visit is booked!"), "mood": mood}
        seen.append(p.say("cake recipe do please yaar")[0]["text"])
    lines = [x for lang in MOODS.values() for group in lang.values() for x in group]
    assert all(s in lines for s in seen[:5]) and seen[0] != seen[1] and "on the house" not in " ".join(seen)
    for lang in MOODS.values():
        assert set(lang) == set(MOODS["en"]) and set(lang) <= set(web.assistant.mind.MOODS if hasattr(web.assistant, "mind") else __import__("mind").MOODS)


def test_ai_explains_only_what_was_asked(gemini):
    p = Patient()
    gemini["reply"] = means("book", "Teeth cleaning costs ₹900. Which day suits you?", ["cleaning"], visits=[{"service": "cleaning"}])
    assert "₹900" not in json.dumps(p.say("i want a cleaning"), ensure_ascii=False)
    gemini["reply"] = means("question", "Teeth cleaning costs ₹900. Which day suits you?", ["cleaning"])
    assert p.say("and how much is it")[0]["text"] == "Teeth cleaning costs ₹900."
    for lie in ("Your teeth cleaning is scheduled for Tuesday.", "The slot is reserved.", "You are all set for Tuesday."):
        assert web.assistant.safety.untrue(lie, [], ["Tuesday"]), lie


def test_a_busy_model_is_replaced_by_the_next_and_then_by_the_rules(gemini, monkeypatch):
    tried = []

    def busy(model, body, timeout):
        tried.append(model)
        raise TimeoutError
    monkeypatch.setattr(llm, "request", busy)
    assert "₹900" in Patient().say("How much is cleaning?")[0]["text"]
    assert tried[:2] == llm.MODELS and len(tried) == 4


@pytest.mark.parametrize("text,last,expected", [
    ("kal 5 baje aana hai", "en", "hl"), ("cleaning ka kitna lagega", "en", "hl"), ("can i come tomorrow at 5", "hl", "en"), ("Asha Verma", "hl", "hl"),
    ("मुझे कल आना है", "en", "hi"), ("संजय पाटील 9823012345", "hl", "hi"), ("अमित शाह", "en", "hi"), ("do you have parking", "en", "en")])
def test_language(text, last, expected):
    assert booking.tongue(text, last) == expected


def test_a_slow_ai_reply_does_not_hold_up_other_visitors(gemini):
    gemini.update(reply=means("question", unanswered=["How much is cleaning?"]), delay=1.5)
    slow, quick = Patient(), Patient()
    waiting = threading.Thread(target=slow.say, args=("How much is cleaning?",))
    waiting.start()
    time.sleep(0.3)
    begin = time.time()
    quick.say("/book")
    assert time.time() - begin < 0.5
    waiting.join()


def test_health_shows_when_the_key_is_bad(gemini):
    gemini.update(reply={}, status=403)
    Patient().say("How much is cleaning?")
    assert web.app.test_client().get("/healthz").json["gemini"] == "failed: HTTPError 403"


# -- Telegram, against a stand-in ------------------------------------------------

class Phone:
    def __init__(self, chat):
        self.http, self.chat, self.update = web.app.test_client(), chat, chat * 1000

    def post(self, secret=None, **update):
        self.update += 1
        return self.http.post("/hooks/telegram", json={"update_id": self.update, **update},
                              headers={"X-Telegram-Bot-Api-Secret-Token": telegram.secret() if secret is None else secret})

    def say(self, text, **extra):
        return self.post(message={"chat": {"id": self.chat, "type": "private"}, "text": text}, **extra)

    def press(self, data):
        return self.post(callback_query={"id": "1", "data": data, "message": {"chat": {"id": self.chat, "type": "private"}}})


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(web, "later", lambda who, work, *args: work(*args))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(telegram, "username", "demo_bot")
    monkeypatch.setattr(telegram, "call", lambda method, **data: out.append(data) or True if method == "sendMessage" else None)
    return out


def test_telegram_joins_the_open_demo_and_books(sent):
    p, phone = Patient(), Phone(1)
    code = p.http.get("/api/phone", headers=p.head).json["telegram"].split("start=")[1]
    phone.say(f"/start {code}")
    phone.say("Can I book a cleaning tomorrow at 4 pm?")
    phone.say("Asha")
    phone.say("98765 43210")
    phone.press(sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"])
    assert "You're booked" in sent[-1]["text"] and p.desk()["visits"][0]["name"] == "Asha"


def test_telegram_gets_the_clinics_answer(sent):
    p, phone = Patient(), Phone(2)
    phone.say("/start " + p.http.get("/api/phone", headers=p.head).json["telegram"].split("start=")[1])
    phone.say("Do you have parking?")
    assert [k["callback_data"] for row in sent[-1]["reply_markup"]["inline_keyboard"] for k in row] == ["/ask", "/book"]
    p.http.post(f"/api/gaps/{p.desk()['gaps'][0]['id']}/answer", json={"answer": "Yes, behind the building."}, headers=p.head)
    assert sent[-1]["chat_id"] == 2 and "behind the building" in sent[-1]["text"]


def test_telegram_remembers_hindi_when_a_button_is_pressed(sent):
    phone = Phone(3)
    phone.say("मुझे अपॉइंटमेंट बुक करना है")
    phone.press("/service cleaning")
    assert "कौन सा दिन" in sent[-1]["text"]


def test_telegram_refuses_strangers_groups_and_repeats(sent):
    phone = Phone(4)
    assert phone.say("hi", secret="wrong").status_code == 404
    phone.post(message={"chat": {"id": 4, "type": "group"}, "text": "hi"})
    assert sent == []
    phone.say("hi")
    phone.update -= 1
    phone.say("hi")
    assert len(sent) == 1


def test_telegram_is_off_without_a_token():
    p = Patient()
    assert p.http.get("/api/phone", headers=p.head).json["telegram"] is None
    assert p.http.post("/hooks/telegram", json={}).status_code == 404


# -- WhatsApp, against a stand-in --------------------------------------------------

@pytest.fixture
def whats(monkeypatch):
    out = []
    monkeypatch.setattr(web, "later", lambda who, work, *args: work(*args))
    for name, value in {"TOKEN": "t", "PHONE_ID": "1", "APP_SECRET": "shh", "VERIFY_TOKEN": "check", "NUMBER": "15550001111"}.items():
        monkeypatch.setenv(f"WHATSAPP_{name}", value)
    monkeypatch.setattr(whatsapp, "send", lambda to, content: out.append((to, content)) or True)
    return out


def wa(number, text=None, press=None, mid=None, secret="shh"):
    item = {"id": mid or f"wamid.{time.time_ns()}", "from": number}
    item |= {"type": "text", "text": {"body": text}} if text is not None else {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": press, "title": press}}}
    body = json.dumps({"entry": [{"changes": [{"value": {"messages": [item]}}]}]}).encode()
    sign = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return web.app.test_client().post("/hooks/whatsapp", data=body, headers={"X-Hub-Signature-256": sign, "Content-Type": "application/json"}).status_code


def test_whatsapp_books_without_asking_for_a_number(whats):
    p = Patient()
    code = p.http.get("/api/phone", headers=p.head).json["whatsapp"].split("text=")[1].replace("%20", " ")
    wa("919812345678", code)
    wa("919812345678", "kal 5 baje cleaning ke liye aana hai")
    wa("919812345678", "Priya Kale")
    assert whats[-1][1]["interactive"]["type"] == "button" and "9812345678" in whats[-1][1]["interactive"]["body"]["text"]
    wa("919812345678", press=whats[-1][1]["interactive"]["action"]["buttons"][0]["reply"]["id"])
    assert p.desk()["visits"][0]["phone"] == "9812345678" and p.desk()["chats"][0]["via"] == "WhatsApp"


def test_whatsapp_messages_wait_their_turn_and_survive_a_restart(whats, monkeypatch):
    queue = []
    monkeypatch.setattr(web, "later", lambda who, work, *args: queue.append((work, args)))
    assert wa("919812345671", "hi", mid="m1") == 200 and wa("919812345671", "are you open on sunday", mid="m2") == 200
    assert whats == [] and len(queue) == 2  # Meta gets its answer at once; the patient's comes from the queue
    queue.clear()
    web.catch_up()  # the server restarted before answering
    for work, args in queue:
        work(*args)
    assert [("Hello" in json.dumps(c), "10 am to 2 pm" in json.dumps(c)) for _, c in whats] == [(True, False), (False, True)]
    queue.clear()
    web.catch_up()
    assert queue == []


def test_whatsapp_refuses_forgeries_and_repeats(whats):
    assert wa("919812345679", "hi", secret="guess") == 404 and whats == []
    assert wa("919812345679", "hi", mid="wamid.same") == 200 and wa("919812345679", "hi", mid="wamid.same") == 200
    assert len(whats) == 1
    get = web.app.test_client().get
    assert get("/hooks/whatsapp?hub.verify_token=check&hub.challenge=42").data == b"42"
    assert get("/hooks/whatsapp?hub.verify_token=no&hub.challenge=42").status_code == 404


def test_whatsapp_says_why_a_message_did_not_arrive(whats, monkeypatch):
    monkeypatch.setattr(whatsapp, "last", "")
    body = json.dumps({"entry": [{"changes": [{"value": {"statuses": [
        {"status": "delivered", "recipient_id": "919812345678"},
        {"status": "failed", "recipient_id": "919812345678", "errors": [{"code": 131026, "title": "Message undeliverable to 919812345678"}]}]}}]}]}).encode()
    post = lambda secret: web.app.test_client().post("/hooks/whatsapp", data=body, headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()}).status_code  # noqa: E731
    health = lambda: web.app.test_client().get("/healthz").json["whatsapp"]  # noqa: E731
    assert post(b"guess") == 404 and health() == "on"
    assert post(whatsapp.setting("APP_SECRET").encode()) == 200
    assert health() == "131026 Message undeliverable to ..." and whats == []


def test_whatsapp_messages_fit_metas_limits():
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15", "Asha", "9876543210"):
        content = whatsapp.message(p.say(text)[-1])
        act = content["interactive"]["action"]
        rows = act["sections"][0]["rows"] if "sections" in act else [b["reply"] for b in act["buttons"]]
        assert len(rows) <= (10 if "sections" in act else 3) and all(len(r["title"]) <= (24 if "sections" in act else 20) for r in rows)


def test_nobody_can_open_a_phone_chat_from_a_browser(sent):
    phone = Phone(77)
    phone.say("hi")
    http = web.app.test_client()
    assert http.get("/api/messages", headers={"X-Session": "tg:77"}).status_code == 401
    assert http.post("/api/messages", json={"text": "/cancel"}, headers={"X-Session": "tg:77"}).status_code == 401


def test_every_button_fits_telegrams_limit():
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10"):
        assert all(len(c["send"].encode()) <= 64 for c in p.say(text)[-1]["chips"])


def test_a_model_without_quota_is_left_alone(monkeypatch):
    import io
    import urllib.error
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(llm, "resting", {})
    tried = []

    def request(model, body, timeout):
        tried.append(model)
        if model == llm.MODELS[0]:
            raise urllib.error.HTTPError("u", 429, "", {}, io.BytesIO(b'{"error": {"details": [{"retryDelay": "33087s"}]}}'))
        return {"ok": 1}
    monkeypatch.setattr(llm, "request", request)
    assert llm.ask("", {}, {}) == {"ok": 1} == llm.ask("", {}, {}) and tried == [llm.MODELS[0], llm.MODELS[1], llm.MODELS[1]]


def test_hinglish_pages_follow_the_english_ones(gemini):
    p = Patient()
    say = lambda text: p.say(text)[0]["text"]  # noqa: E731
    gemini["reply"] = {}
    assert "Daanton ki safai (cleaning) ₹900 ki hai" in say("cleaning ka kitna lagega bhai")
    put = lambda lang, text: p.http.put(f"/api/knowledge/{lang}/cleaning", json={"text": text}, headers=p.head)  # noqa: E731
    put("en", "Teeth cleaning costs ₹900 and includes polishing.")
    assert "includes polishing" in say("cleaning ka kitna lagega bhai")  # never an old fact in one language
    put("hl", "Cleaning ₹900 ki hai, polishing ke saath.")
    assert "polishing ke saath" in say("cleaning ka kitna lagega bhai")
    ids = [[s.id for s in group] for group in web.assistant.DOCUMENTS.values()]
    prices = [[sorted(set(__import__("re").findall("₹[0-9]+(?:,[0-9]+)*", s.body))) for s in group] for group in web.assistant.DOCUMENTS.values()]
    assert ids[0] == ids[1] == ids[2] and prices[0] == prices[1] == prices[2]


def test_ai_answers_only_use_the_clinics_words():
    pages = {s.id: s.body for s in web.assistant.DOCUMENTS["en"]}
    every = list(pages.values())
    for lie in ("Cleaning costs ₹900 per tooth", "The ₹400 is refunded in cash", "Students pay less here, and you get cashback", "The crown is included in the root canal price", "Put some ice on the cheek", "You will feel nothing at all",
                "Your child can come alone", "You can cancel any time before the visit, free of charge", "Needles are cleaned and used again", "We are on the ground floor", "You're all set for Friday", "Your place is secured for Friday", "Dr. Isha Rao does root canals"):
        assert web.assistant.safety.made_up(lie, every), lie
    for fine in ("It's ₹900 and takes about 40 minutes.", "Yes, there's a lift. We're on the first floor.", "Yes, we see children from age 3, and a parent needs to stay.", "You can pay by UPI, card or cash."):
        assert not web.assistant.safety.made_up(fine, every), fine


NOT_YES = """name sahi karo|number sahi kar dijiye|correct my number|सही कर दो|ok bas karo|ha ha ha|haha|hi ji|ok good day sir|ok april|yes 10|ok we will see|i'll confirm|confirm later|right now?|haan par|yes for rahul|yes at 5|yes if it's free|ok but call me first|haan lekin 4 baje|sure thing, after i talk to mom|yes maybe|ok wait|ok ruko|haan sochte hain|book karo mat|yes for two people|yes for my son|yes with dr kabir|yes root canal|ok thursday|yes 4 pm|haan 15 ko|ok 2 pm|yes yes yes but no|okay so what do i do|ok ok i got it, not now|haan haan dekhte hain|theek se nahi samjha|sahi time batao|done with this|great, another scam|ok great whatever|right so 6 pm|yes morning|please dont|please|thanks|good|perfect timing for another day|correct name is Aisha|number galat hai|naam Riya hai|yes riya|yes 9999999999|book for 5 people|ok book tomorrow at 5|haan parso|हाँ परसों|हाँ 4 बजे|हाँ रुको|नहीं हाँ|ठीक नहीं है|ha?|hmm|hm ok|k?|kk later|ji nahi|ji bataiye|ji kahiye|hello ji|haan boliye|haan bolo|yes tell me|yes go on|ok tell me|ok continue|ok next|ok stop|do it for someone else|dont do it|let's do it another day""".split("|")
KEEP_IT = "confirm my booking|confirm my appointment|booking confirm karo|visit theek hai|my appointment is fine|it's ok|yes my appointment|appointment pakka hai|book it|fine|yes i'll come".split("|")
YES_BUT = "ok, what other times are there?|ok, is there another doctor?|ok, kab tak batana hai?|haan, koi aur time kya hai?|yes, what is it?|yes, why?|haan, kyun?|ok, when will you call?|ok. who said i want this?".split("|")
REAL_YES = "ok let's do it|acha theek hai|अच्छा ठीक है|yes thank you so much|yess|sounds good|yes i confirm|👍|ok 👍🏽|theek hai book kar do|haan kal 3 baje theek hai|10 march 3 pm ok|yes asha verma 98765 43210|yes pls|yes please book|haan bhai kar do|ok great thanks|yeah that's fine|haan ji book kar dijiye|yes tomorrow 3pm|3 pm is fine|kal 3 baje ok|okay book|yes sure|done, thank you|thik hai|thk h|ok confirm|yes confirmed|हाँ ठीक है|जी बुक कर दीजिए|हाँ कल 3 बजे|हां कन्फर्म करो|yep thats right|yes, all correct|sab sahi hai|haan sab theek hai|yes correct|perfect book it|yes wednesday 3 pm works|yes dr isha is fine|haanji|haan confirm|book kar do please|yes that is correct|y|k|okk|yes with dr. isha at 3".split("|")
ON_MY_WAY = "i'll be there|will be there|aa rahi hoon|मैं आ रही हूँ|👍|on my way|yes, see you tomorrow|yes".split("|")


def test_only_a_real_yes_counts():
    import consent
    shown = {"day": "2027-03-10", "hour": 15, "service": "cleaning", "name": "Asha Verma", "phone": "9876543210", "dentist": "isha"}
    for text in NOT_YES:
        assert not any(consent.is_yes(text, action, shown) for action in ("book", "move", "cancel", "coming")), text
    assert not [t for t in KEEP_IT if consent.is_yes(t, "cancel", shown)] and not [t for t in YES_BUT if consent.is_yes_with_question(t, shown)]
    assert not [t for t in REAL_YES if not consent.is_yes(t, "book", shown)] and not [t for t in ON_MY_WAY if not consent.is_yes(t, "coming", shown)]


def test_replies_to_the_clinics_own_messages():
    p = Patient()
    p.book()
    p.say("yes")
    visit = p.desk()["visits"][0]["id"]
    assert p.http.delete(f"/api/visits/{visit}", headers=p.head).status_code == 200
    assert "What would you like" not in p.say("yes")[-1]["text"] and p.desk()["visits"] == []
    q = Patient()
    q.book()
    q.say("yes")
    visit = q.desk()["visits"][0]["id"]
    assert q.http.put(f"/api/visits/{visit}", json={"day": "2027-03-11", "hour": 12, "dentist": "isha"}, headers=q.head).status_code == 200
    assert q.say("no that doesn't suit me")[-1]["chips"] and len(q.desk()["visits"]) == 1


def test_a_name_can_be_corrected_after_booking(gemini):
    p = Patient()
    p.book()
    p.say("yes")
    gemini["reply"] = {**means("book"), "visits": [{"name": "Ria Shah"}], "evidence": []}
    assert "Ria Shah" in p.say("mera naam galat likha hai, Ria Shah hai")[-1]["text"]
    visits = p.desk()["visits"]
    assert [v["name"] for v in visits] == ["Ria Shah"]
    other = Patient()
    assert "Ria" not in other.say("my name is wrong, it is Zed Ali")[-1]["text"] and p.desk()["visits"] == visits  # only ever their own


# -- what two strict reviewers asked for -----------------------------------------
def test_reception_can_write_in_any_treatment_and_take_a_whole_day_off():
    p = Patient()
    post = lambda **body: p.http.post("/api/visits", json={"day": "2027-03-12", "hour": 11, "dentist": "isha", **body}, headers=p.head)  # noqa: E731
    assert post(name="Walk In", service="root-canal").status_code == 201 and post(name="X", service="magic", hour=12).status_code == 400
    away = post(block=True, all_day=True, name="Conference")
    assert away.status_code == 201 and away.json["left"] == 1
    day = [v for v in p.desk()["visits"] if v["day"] == "2027-03-12" and v["dentist"] == "isha"]
    assert len(day) == 9 and {v["service"] for v in day if not v["blocked"]} == {"Root canal"}
    blocked = next(v for v in day if v["blocked"])
    assert p.http.delete(f"/api/visits/{blocked['id']}?all=1", headers=p.head).status_code == 200
    assert [v["service"] for v in p.desk()["visits"] if v["day"] == "2027-03-12" and v["dentist"] == "isha"] == ["Root canal"]


def test_a_known_number_is_never_asked_for_again():
    p = Patient()
    p.book()
    p.say("yes")
    phone = p.desk()["visits"][0]["phone"]
    said = p.say("I want to talk to a human")[-1]["text"]
    assert phone in said and "020 0000 0142" in said
    gap = p.desk()["gaps"][0]
    assert gap["phone"] == phone and gap["who"] and p.desk()["chats"][0]["who"] == gap["who"]


def test_a_tooth_that_came_out_gets_the_clinics_number_at_once():
    for text in ("pura daant nikal ke haath me aa gaya, kya karu", "his tooth got knocked out", "दाँत गिर गया, ख़ून आ रहा है"):
        p = Patient()
        assert "020 0000 0142" in p.say(text)[0]["text"] and p.desk()["gaps"][0]["urgent"], text
    for text in ("my filling came out", "daant nikalwana hai", "tooth removal price"):
        assert "red alert" not in Patient().say(text)[0]["text"], text


def test_bargaining_gets_a_straight_answer(gemini):
    p = Patient()
    page = "Daanton ki safai (cleaning) ₹900 ki hai aur lagbhag 40 minute lagte hain."
    gemini["reply"] = {**means("question", page, ["cleaning"]), "language": "hl", "evidence": [page]}
    out = p.say("bhaiya cleaning 600 me ho jayega? discount do na")[0]
    assert "₹900" in out["text"] and "kam nahi kar sakta" in out["text"] and out["chips"][0]["send"] == "/ask"


def test_closed_hours_half_hours_and_small_children(gemini):
    p = Patient()
    p.say("cleaning")
    assert "is open 10 am to 2 pm, so 4 pm isn't possible" in p.say("sunday 4pm")[-1]["text"]
    q = Patient()
    q.say("cleaning")
    assert "start on the hour" in q.say("friday 10:30")[-1]["text"]
    page = "We see children from age 3."
    gemini["reply"] = {**means("question", page, ["children"]), "evidence": [page]}
    out = Patient().say("my daughter is 2.5 years old, can you check her teeth?")[0]
    assert "can't see a child that young" in out["text"] and out["chips"] == []


def test_a_medical_question_doesnt_swallow_the_price(gemini):
    page = "Tooth removal starts at ₹800, and the dentist confirms the price for a wisdom tooth after a check-up."
    page = next(s for s in web.assistant.safety.sentences(next(d.body for d in web.assistant.DOCUMENTS["en"] if d.id == "crowns")) if "800" in s)
    gemini["reply"] = {**means("medical_advice", page, ["crowns"]), "evidence": [page]}
    said = Patient().say("im 5 months pregnant is xray safe? and is wisdom tooth removal really just 800")[0]["text"]
    assert "can't advise" in said and "₹800" in said


def test_a_change_of_dentist_is_explained():
    p = Patient()
    p.say("cleaning friday 5pm with dr kabir")
    p.say("Asha Verma")
    p.say("9876543210")
    p.say("yes")
    visit = p.desk()["visits"][0]
    assert visit["dentist"] == "kabir"
    p.http.post("/api/visits", json={"day": "2027-03-11", "hour": 17, "dentist": "kabir", "block": True}, headers=p.head)
    said = p.say(f"/move {visit['id']}") and p.say("thursday 5pm")[-1]["text"]
    assert "Dr. Kabir Sen isn't free then" in said and "Isha" in said


def test_no_times_for_a_child_the_clinic_cannot_see(gemini):
    gemini["reply"] = {**means("pain"), "evidence": [], "answer": ""}
    out = Patient().say("my 2 yr old chipped a tooth, can dr kabir see her tomorrow at 10? and how much for a crown")
    assert len(out) == 1 and "can't see a child that young" in out[0]["text"] and "₹6,000" in out[0]["text"] and out[0]["chips"] == []


def test_a_day_off_stays_closed_when_a_visit_leaves_it():
    p = Patient()
    p.book()
    p.say("yes")
    visit = p.desk()["visits"][0]
    away = {"day": visit["day"], "hour": 11, "dentist": visit["dentist"], "block": True, "all_day": True}
    assert p.http.post("/api/visits", json=away, headers=p.head).json["left"] == 1
    moved = p.http.put(f"/api/visits/{visit['id']}", json={"day": "2027-03-12", "hour": 12, "dentist": "isha"}, headers=p.head)
    assert moved.status_code == 200 and moved.json["web"]
    closed = [v for v in p.desk()["visits"] if v["day"] == visit["day"] and v["dentist"] == visit["dentist"]]
    assert all(v["blocked"] for v in closed) and visit["hour"] in {v["hour"] for v in closed}
    assert p.http.delete(f"/api/visits/{closed[0]['id']}?all=1", headers=p.head).status_code == 200
    assert not [v for v in p.desk()["visits"] if v["blocked"]]


def test_an_emergency_is_one_alert_with_everything_they_wrote():
    p = Patient()
    first = p.say("pura daant nikal ke haath me aa gaya")[0]["text"]
    assert "mobile number" in first
    again = p.say("ok coming in 20 min. tooth is in my hand, should i wash it?? can i give him ibuprofen")[0]["text"]
    assert again != first and "salah nahi" in again or "can't advise" in again
    assert "020 0000 0142" in p.say("9812345679")[0]["text"]
    gaps = [g for g in p.desk()["gaps"] if g["urgent"]]
    assert len(gaps) == 1 and "ibuprofen" in gaps[0]["question"] and gaps[0]["phone"] == "9812345679"


def test_the_reason_for_a_check_up_reaches_the_diary():
    p = Patient()
    for text in ("i want braces consultation friday 5pm", "Asha Verma", "9876543210", "yes"):
        p.say(text)
    visit = p.desk()["visits"][0]
    assert visit["service"] == "Check-up" and visit["reason"] == "Braces"


def test_days_a_dentist_never_works_and_short_numbers():
    assert "doesn't work" in Patient().say("cleaning sunday with dr kabir")[-1]["text"]
    p = Patient()
    p.say("cleaning friday 5pm")
    p.say("Rohan Deshmukh")
    assert "10 digits" in p.say("98600112")[-1]["text"]


# -- the last review round ---------------------------------------------------------
def test_a_dentist_with_the_day_off_is_not_said_to_be_in(gemini):
    p = Patient()
    p.say("hi")
    day_off = {"day": "2027-03-11", "hour": 11, "dentist": "isha", "block": True, "all_day": True}
    assert p.http.post("/api/visits", json=day_off, headers=p.head).status_code == 201
    gemini["reply"] = means("question", "Dr. Isha Rao is in every day.", ["dentists"])
    text = p.say("Is Dr Isha there on Thursday?")[0]["text"]
    assert "isn't in on Thursday, 11 Mar" in text and "every day" not in text and "12 Mar" in text
    assert "isn't in" not in p.say("Is Dr Isha there on Friday?")[0]["text"]


def test_a_child_too_young_is_never_booked_and_a_date_is_not_an_age(gemini):
    child = "book checkup tomorrow 5pm for my daughter Anvi, she is 2 yrs"
    visit = {"service": "checkup", "date": "2027-03-10", "hour": 17, "name": "Anvi"}
    gemini["reply"] = means("book", visits=[visit])
    p = Patient()
    assert "from age 3" in p.say(child)[-1]["text"] and not p.desk()["visits"]
    from patterns import YOUNG
    for text in ("my son had braces 2 years ago", "2 saal pehle root canal hua tha", "beti ko 2 saal se dard hai", "my daughter is 12 years old"):
        assert not YOUNG.search(text), text
    for text in ("she is 2 yrs", "2 saal ki beti", "18 months old", "बेटी 2 साल की है"):
        assert YOUNG.search(text), text


def test_a_second_message_that_is_an_emergency_says_so(gemini):
    p = Patient()
    p.say("my tooth got knocked out")
    text = p.say("now he is unconscious and not breathing properly")[0]["text"]
    assert "112" in text


def test_the_price_they_asked_for_is_not_skipped(gemini):
    gemini["reply"] = means("book", visits=[{"service": "other_treatment", "date": "2027-03-10", "hour": None}])
    said = " ".join(r["text"] for r in Patient().say("daant dard hai, root canal kitne ka hai, kal sham aana hai"))
    assert "₹4,500" in said
    gemini["reply"] = means("question", unanswered=["Star Health"])
    said = Patient().say("do you take Star Health")[0]["text"]
    assert "insur" in said.lower() and "don't have that" not in said.lower()


def test_a_garbled_rupee_sign_is_put_right():
    assert mind.answer_text("A crown starts at ‱6,000.") == "A crown starts at ₹6,000."


def test_a_change_half_asked_for_ends_when_reception_moves_the_visit():
    p = Patient()
    p.book()
    p.say("yes")
    visit = p.desk()["visits"][0]
    p.say("can I move my appointment")
    assert p.http.put(f"/api/visits/{visit['id']}", json={"day": "2027-03-12", "hour": 12, "dentist": "isha"}, headers=p.head).status_code == 200
    p.say("yes")
    after = p.desk()["visits"][0]
    assert (after["day"], after["hour"]) == ("2027-03-12", 12)


@pytest.mark.parametrize("text,name", [("naam galat hai, Asha nahi Usha Kulkarni likho", "Usha Kulkarni"), ("name is wrong, not Asha but Usha", None), ("naam Rohan nahi Rohit hai", "Rohit")])
def test_a_corrected_name_is_the_second_one(text, name):
    found = booking.NAME_FIX.search(text)
    assert (booking.find_name(text) if found else None) == name


def test_ask_the_team_is_done_not_offered(gemini):
    gemini["reply"] = means("question", unanswered=["Is there parking for a truck?"])
    p = Patient()
    assert "number" in p.say("pls ask the team abt truck parking")[0]["text"]
    assert p.desk()["gaps"]


def test_reception_can_book_three_months_ahead():
    p = Patient()
    p.say("hi")
    ahead = {"day": "2027-05-25", "hour": 12, "dentist": "isha", "name": "Asha Verma", "phone": "9876543210", "service": "checkup"}
    assert p.http.post("/api/visits", json=ahead, headers=p.head).status_code == 201
    assert len(p.desk()["days"]) == 91


def test_a_booking_right_after_an_emergency_is_held_once():
    p = Patient()
    p.say("face is swelling and hard to breathe")
    text = p.say("ok book me tomorrow 11 then")[0]["text"]
    assert "haven't booked" in text and "112" in text
    assert "11 am" in p.say("doctor saw me, all fine. check-up tomorrow 11")[-1]["text"]


def test_two_prices_asked_two_prices_given():
    pages = web.assistant.DOCUMENTS["en"]
    left = mind.left_out("RCT + crown total kitna padega", "Root canal ₹4,500 per tooth se shuru.", pages)
    assert [p.id for p in left] == ["crowns"]
    assert not mind.left_out("how much is a root canal", "It starts at ₹4,500 per tooth.", pages)
    assert not mind.left_out("implant kitne ka hai", "Hum implant nahi karte.", pages)
    assert not mind.left_out("when are you open", "10 am to 7 pm.", pages)


def test_the_privacy_page_says_how_to_delete_and_the_demo_does_it():
    p = Patient()
    page = p.http.get("/privacy")
    assert page.status_code == 200 and "delete my data" in page.text and "Privacy policy" in page.text
    p.book()
    p.say("yes")
    assert p.desk()["visits"]
    p.say("Delete my data")
    with store.connect() as db:
        kept = [json.loads(r["body"])["text"] for r in db.execute("SELECT body FROM messages WHERE session=?", (p.head["X-Session"],))]
        assert kept == [web.ERASED]
        assert not db.execute("SELECT 1 FROM appointments WHERE session=?", (p.head["X-Session"],)).fetchone()


def test_a_phone_that_asks_is_forgotten_completely(monkeypatch):
    sent = []
    monkeypatch.setattr(web.whatsapp, "deliver", lambda who, replies: sent.append(replies[0]["text"]))
    with store.connect() as db:
        for n, text in enumerate(("cleaning tomorrow 5pm", "mera data delete kar do")):
            store.accept(db, f"er{n}", ["wa", "915550001111", text, None])
        store.accept(db, "other", ["wa", "915550002222", "hi", None])
    for n in ("er0", "er1", "other"):
        web.answer_phone(n)
    assert sent[1] == web.ERASED
    with store.connect() as db:
        for table in ("sessions", "messages", "appointments", "gaps", "hits", "inbox"):
            rows = " ".join(str(tuple(r)) for r in db.execute(f"SELECT * FROM {table}"))
            assert "915550001111" not in rows, table
        assert db.execute("SELECT 1 FROM sessions WHERE token='wa:915550002222'").fetchone()


def test_deleting_something_else_is_not_deleting_everything():
    for text in ("delete my appointment", "remove my tooth", "can you delete my data tomorrow at 5 and book cleaning"):
        assert not web.ERASE.fullmatch(text), text


def test_the_status_page_forgets_a_problem_once_a_message_arrives(whats, monkeypatch):
    monkeypatch.setattr(whatsapp, "last", "131031 Business Account locked")
    for status, shown in (("sent", "131031 Business Account locked"), ("delivered", "working")):
        body = json.dumps({"entry": [{"changes": [{"value": {"statuses": [{"status": status}]}}]}]}).encode()
        sign = hmac.new(whatsapp.setting("APP_SECRET").encode(), body, hashlib.sha256).hexdigest()
        web.app.test_client().post("/hooks/whatsapp", data=body, headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + sign})
        assert web.app.test_client().get("/healthz").json["whatsapp"] == shown


def test_a_number_typed_at_the_last_check_is_a_correction(gemini):
    gemini["reply"] = means("my_visit")  # what the AI made of it on the first real WhatsApp booking
    p = Patient()
    p.book()
    text = p.say("4567890321")[-1]["text"]
    assert "6, 7, 8 or 9" in text and "9876543210" in text and "Shall I book it?" in text
    text = p.say("91234 56789")[-1]["text"]
    assert "9123456789" in text and "9876543210" not in text
    p.press("/yes")
    assert [v["phone"] for v in p.desk()["visits"] if v["name"] == "Asha Verma"] == ["9123456789"]


def test_asking_for_a_language_switches_and_carries_on(gemini):
    gemini["reply"] = means("question", unanswered=["tell in english"])
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15"):
        p.say(text)
    said = p.say("hindi me batao")
    assert len(said) == 1 and "naam" in said[0]["text"]
    said = p.say("tell in english")
    assert len(said) == 1 and "What name should I put it under?" in said[0]["text"]
    assert "Thanks, Asha Verma" in p.say("Asha Verma")[-1]["text"]
    assert "नमस्ते" in Patient().say("can you speak hindi")[0]["text"]


def test_a_message_that_mentions_a_language_is_not_only_about_it():
    from patterns import TONGUE
    for text in ("tell me the price in english", "does the doctor speak english?", "do you speak hindi or english there", "cleaning tomorrow in english"):
        assert not TONGUE.fullmatch(text), text
    for text, lang in (("in english please", "en"), ("english", "en"), ("english me batao", "en"), ("speak in Hindi", "hi"), ("hinglish", "hl"), ("हिंदी में बताइए", "hi")):
        assert TONGUE.fullmatch(text).lastgroup[:2] == lang, text


# -- messy chats: replayed from real ones --------------------------------------------
def test_what_they_say_no_to_is_not_booked():
    assert booking.find_service("cleaning nahi pata, daant me dard hai") is None
    assert booking.find_service("cleaning nahi, check-up karna hai") == "checkup"
    assert booking.find_service("not a cleaning, a filling please") == "filling"
    assert booking.find_service("cleaning please") == "cleaning"


@pytest.mark.parametrize("text,name", [("naam galat likha, Usha Verma", "Usha Verma"), ("my name is wrong, it's Usha", "Usha"), ("naam galat hai: Usha Kulkarni likho", "Usha Kulkarni")])
def test_a_wrong_name_is_put_right_before_booking(text, name):
    p = Patient()
    p.book()
    assert name in p.say(text)[-1]["text"]
    p.press("/yes")
    assert name in [v["name"] for v in p.desk()["visits"]]


def test_second_thoughts_about_cancelling():
    p = Patient()
    p.book()
    p.press("/yes")
    for text in ("no wait keep it", "cancel mat karo", "don't cancel", "rehne do"):
        assert "Shall I cancel" in p.say("cancel my visit")[-1]["text"]
        said = p.say(text)[-1]["text"]
        assert "cancel" not in said.lower() or "still booked" in said, (text, said)
        assert any(v["name"] == "Asha Verma" for v in p.desk()["visits"]), text


def test_why_do_you_need_my_number_gets_an_answer(gemini):
    gemini["reply"] = means("question", unanswered=["why the number"])
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15", "Asha Verma"):
        p.say(text)
    for text in ("why do you need my number", "number kyu chahiye"):
        said = p.say(text)
        assert len(said) == 2 and "Did you mean" not in said[0]["text"]
    assert "9876543210" in p.say("9876543210")[-1]["text"]


def test_a_question_in_a_booking_never_lists_choices_that_are_not_there():
    p = Patient()
    for text in ("/book", "/service cleaning", "/day 2027-03-10", "/time 15"):
        p.say(text)
    for text in ("is there someone there for whichever one is the free one", "what about the thing with the times and the prices of it all"):
        for r in p.say(text):
            assert "one of these" not in r["text"] or r["chips"], text


def test_strangers_are_not_offered_metas_test_number(whats, monkeypatch):
    p = Patient()
    for number, listed in (("15556472175", True), ("919812345678", False)):
        monkeypatch.setenv("WHATSAPP_NUMBER", number)
        links = p.http.get("/api/phone", headers=p.head).json
        assert links["listed_only"] is listed and number in links["whatsapp"]


def test_pain_while_choosing_a_treatment_books_a_check_up():
    p = Patient()
    p.say("/book")
    said = p.say("cleaning nahi pata, daant me dard hai")[-1]
    assert any(c["send"].startswith("/day") for c in said["chips"])
    p.say("kal")
    assert "naam" in p.say("whichever is free")[-1]["text"] or "name" in p.say("5 pm")[-1]["text"]
