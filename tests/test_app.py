import json
import os
import sys
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ["DATABASE"] = os.path.join(tempfile.mkdtemp(), "test.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as web  # noqa: E402
import booking  # noqa: E402
import llm  # noqa: E402
import store  # noqa: E402


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    # A Tuesday, 11:20 in the morning.
    monkeypatch.setattr(booking, "now", lambda: datetime(2027, 3, 9, 11, 20, tzinfo=booking.ZONE))
    with store.connect() as db:
        db.execute("DELETE FROM hits")


class Patient:
    def __init__(self):
        self.http = web.app.test_client()
        self.head = {"X-Session": self.http.post("/api/session").json["token"]}
        self.seen = 0

    def say(self, text, lang="en"):
        r = self.http.post("/api/messages", json={"text": text, "lang": lang}, headers=self.head)
        assert r.status_code == 200, r.json
        new = self.http.get(f"/api/messages?after={self.seen}", headers=self.head).json["messages"]
        self.seen = new[-1]["id"]
        return [m for m in new if m["role"] == "desk"]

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
    assert "won't guess" in p.say("Do you have parking?")[0]["text"]
    p.say("/ask")
    p.say("+91 98765 43210")
    gap = p.desk()["gaps"][0]
    assert gap["phone"] == "9876543210"
    p.http.post(f"/api/gaps/{gap['id']}/answer", json={"answer": "Yes, free behind the building."}, headers=p.head)
    reply = p.say("is there parking")
    assert reply[0]["kind"] == "team"
    assert reply[1]["text"] == "Yes, free behind the building." and reply[1]["source"]["file"] == "Clinic team"


def test_medical_replies_are_not_reused_for_other_patients():
    p = Patient()
    p.say("Which antibiotic should I take?")
    gap = p.desk()["gaps"][0]
    p.http.post(f"/api/gaps/{gap['id']}/answer", json={"answer": "Please come in today."}, headers=p.head)
    assert "can't give medical advice" in p.say("Which antibiotic should I take?")[-1]["text"]


def test_booking_from_start_to_finish():
    p = Patient()
    assert "Shall I book it?" in p.book()["text"]
    assert p.desk()["visits"] == []  # nothing is saved before they confirm
    assert "You're booked" in p.say("yes")[0]["text"]
    assert p.desk()["visits"][0]["day"] == "Wednesday, 10 Mar"


def test_booking_in_one_sentence():
    reply = Patient().say("Can I book a cleaning tomorrow at 4 pm?")[0]
    assert "Wednesday, 10 Mar at 4 pm" in reply["text"]


def test_question_in_the_middle_of_a_booking():
    p = Patient()
    p.say("/book")
    p.say("/service cleaning")
    side, back = p.say("Do you take UPI?")
    assert "UPI" in side["text"] and "Which day" in back["text"]


def test_two_people_cannot_take_the_same_time():
    a = Patient()
    b = Patient()
    with store.connect() as db:
        db.execute("UPDATE sessions SET workspace=? WHERE token=?", (a.head["X-Session"], b.head["X-Session"]))
    a.book()
    b.book("Ravi")
    assert "You're booked" in a.say("yes")[0]["text"]
    late = b.say("yes")[0]
    assert "just took that time" in late["text"] and "3 pm" not in [c["label"] for c in late["chips"]]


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


def test_hindi():
    p = Patient()
    assert "₹900" in p.say("सफाई का खर्च कितना है?")[0]["text"]
    assert "किसलिए" in p.say("मुझे अपॉइंटमेंट बुक करना है")[0]["text"]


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
            data = json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(calls["reply"])}]}}]}).encode()
            self.send_response(calls.get("status", 200))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm, "BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    yield calls
    server.shutdown()


def test_ai_answer_is_used_when_it_checks_out(gemini):
    gemini["reply"] = {"supported": True, "answer": "It's ₹900 and takes 40 minutes.", "source_ids": ["cleaning"]}
    assert Patient().say("How much is cleaning?")[0]["text"] == "It's ₹900 and takes 40 minutes."
    assert gemini["key"] == "test-key" and gemini["path"].endswith(":generateContent")


@pytest.mark.parametrize("bad", [
    {"supported": True, "answer": "It's only ₹10!", "source_ids": ["cleaning"]},   # invented price
    {"supported": True, "answer": "It's ₹900.", "source_ids": ["made-up"]},         # invented source
    {"supported": True, "answer": "It's ₹900.", "source_ids": []},                  # no source
    {"nonsense": 1},
])
def test_bad_ai_answers_never_reach_the_patient(gemini, bad):
    gemini["reply"] = bad
    assert Patient().say("How much is cleaning?")[0]["text"].startswith("Teeth cleaning costs ₹900")


def test_ai_outage_falls_back_to_the_documents(gemini):
    gemini.update(reply={}, status=503)
    assert "₹900" in Patient().say("How much is cleaning?")[0]["text"]


def test_ai_can_say_it_does_not_know(gemini):
    gemini["reply"] = {"supported": False, "answer": "", "source_ids": []}
    assert "won't guess" in Patient().say("Do you clean carpets?")[0]["text"]
