"""Fills a demo with a believable week, so a visitor sees a working clinic and not an empty screen.

The sample chats are produced by the receptionist itself, not written by hand.
"""

import json
import time

import assistant
import booking
import store

# (days from today, hour, name, service)
VISITS = [
    (0, 11, "Farida Shaikh", "checkup"),
    (0, 15, "Joseph D'Souza", "filling"),
    (0, 17, "Meenal Joshi", "cleaning"),
    (1, 10, "Harpreet Gill", "cleaning"),
    (1, 12, "Kavya Nair", "checkup"),
    (1, 16, "Arvind Rao", "whitening"),
    (2, 11, "Sunita Pawar", "filling"),
    (2, 14, "Imtiaz Ali Khan", "checkup"),
    (3, 10, "Neha Bansal", "checkup"),
    (3, 17, "Thomas Kurian", "cleaning"),
    (3, 18, "Ritu Saxena", "cleaning"),
    (4, 13, "Devika Menon", "checkup"),
    (5, 12, "Gaurav Shetty", "filling"),
    (6, 11, "Pooja Kulkarni", "cleaning"),
    (7, 12, "Rekha Iyer", "cleaning"),
    (8, 10, "Nikhil Batra", "checkup"),
    (9, 16, "Shabnam Qureshi", "filling"),
    (11, 11, "Ananya Dutta", "checkup"),
]
MORE = [
    (0, 12, "Lalita Phadke", "cleaning"),
    (0, 16, "Yusuf Merchant", "checkup"),
    (1, 11, "Sneha Bhatt", "filling"),
    (1, 15, "Dinesh Solanki", "checkup"),
    (1, 17, "Maria Fernandes", "cleaning"),
    (2, 10, "Omkar Patil", "cleaning"),
    (2, 16, "Zoya Mirza", "checkup"),
    (2, 17, "Hemant Rane", "filling"),
    (3, 12, "Leela Krishnan", "whitening"),
    (4, 11, "Aditi Sathe", "cleaning"),
    (4, 16, "Prakash Hegde", "checkup"),
    (5, 10, "Rukhsana Begum", "checkup"),
    (7, 15, "Kiran Desai", "filling"),
    (8, 14, "Sameer Kohli", "cleaning"),
]
VISITS += MORE
CHATS = [
    ("Kavya", ["Are you open on Sunday?", "how much for a checkup", "ok thanks"], 5200),
    ("Rakesh", ["mere bete ko dikhana hai, bachche dekhte ho?", "Do you remove milk teeth?"], 1500),
]


def fill(db, workspace):
    today, now = booking.now().date(), time.time()
    who = list(booking.DENTISTS)
    for n, (days, hour, name, service) in enumerate(VISITS):
        day = today + booking.timedelta(days)
        if hour in booking.hours(day):
            here = [d for d in who if booking.works(d, day)]
            db.execute(
                "INSERT OR IGNORE INTO appointments(session,workspace,service,day,hour,dentist,name,phone,created,changed) VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("sample", workspace, service, str(day), hour, here[n % len(here)], name, "sample number", now, now),
            )
    for who, lines, ago in CHATS:
        token = f"sample:{who}:{workspace}"
        db.execute("INSERT INTO sessions(token,workspace,created) VALUES(?,?,?)", (token, workspace, now))
        for i, line in enumerate(lines):
            session = db.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
            turn = assistant.Turn(db, session, line, "en", ai=False)
            replies = turn.run()
            at = now - ago + i * 25
            store.say(db, token, workspace, "patient", at, text=line)
            for reply in replies if isinstance(replies, list) else [replies]:
                store.say(db, token, workspace, "desk", at + 2, **reply)
            db.execute("UPDATE sessions SET state=? WHERE token=?", (json.dumps(turn.state, ensure_ascii=False), token))
