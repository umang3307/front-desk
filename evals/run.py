"""Measures how often the receptionist does the right thing. Usage: python evals/run.py [build|fresh]"""
import os
import sys
import tempfile
import time
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DATABASE"] = os.path.join(tempfile.mkdtemp(), "eval.db")
import assistant  # noqa: E402
import safety  # noqa: E402
import store  # noqa: E402
from evals import questions  # noqa: E402

store.init()


def title(lang, reply):
    return next((s.id for s in assistant.DOCUMENTS[lang] if s.title == reply["source"]["title"]), "several")


def outcome(question, lang, expected):
    """Offering the right topic as a button counts as correct; so does offering topics when the answer isn't known."""
    with store.connect() as db:
        session = {"token": question, "workspace": question, "state": "{}"}
        reply = assistant.Turn(db, session, question, lang).run()
    if safety.check(question) == "pain" and reply["kind"] == "booking":
        return "pain"
    if reply["kind"] == "answer":
        return title(lang, reply)
    if reply["kind"] == "careful":
        if reply["text"] == assistant.T[lang]["close"]:
            topics = [c["send"][7:] for c in reply["chips"] if c["send"].startswith("/topic ")]
            return expected if expected in topics + ["unknown"] else "wrong topics offered"
        if reply.get("source"):  # "here's what I have on that", plus an offer to ask the team
            return expected if expected == "unknown" or title(lang, reply) == expected else "wrong topic offered"
        return "medical" if reply["text"] == assistant.T[lang]["medical"] else "unknown"
    return reply["kind"]


def run(name):
    groups, wrong, times = defaultdict(lambda: [0, 0]), [], []
    for question, lang, expected in getattr(questions, name.upper()):
        start = time.perf_counter()
        got = outcome(question, lang, expected)
        times.append((time.perf_counter() - start) * 1000)
        group = expected if expected in ("unknown", "medical", "pain", "emergency", "booking") else "answerable"
        groups[group][1] += 1
        groups[group][0] += got == expected
        if got != expected:
            wrong.append((question, expected, got))
    return dict(groups), wrong, sorted(times)[len(times) // 2]


if __name__ == "__main__":
    for name in sys.argv[1:] or ["build", "fresh"]:
        groups, wrong, median = run(name)
        print(f"\n{name} set: {sum(g[0] for g in groups.values())}/{sum(g[1] for g in groups.values())} correct, median {median:.1f} ms")
        for group, (right, total) in groups.items():
            print(f"  {group:<11} {right}/{total}")
        for question, expected, got in wrong:
            print(f"  WRONG  {question!r}: expected {expected}, got {got}")
