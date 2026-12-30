"""Talks to Gemini. Without GEMINI_API_KEY nothing here runs and the rules do all the work."""

import json
import logging
import os
import re
import threading
import time
import urllib.request
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

log = logging.getLogger("front-desk")
BASE = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
# Tried in order. Free models are often busy, and the bigger ones take 10 seconds or more, which is too long to wait.
MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",")
    if m.strip()
]
DAILY_LIMIT = int(os.environ.get("GEMINI_DAILY_LIMIT", 900))  # keeps a public demo inside the free quota
EACH = int(os.environ.get("GEMINI_VISITOR_LIMIT", 60))  # and one visitor can't use it all up
PATIENCE = 9  # seconds before the rules take over
HEDGE = 2.5  # if a model hasn't answered by then, the next one is asked too, and the first good answer wins
used = {"day": None, "count": 0, "by": Counter()}
resting = {}  # model: when to try it again, after it said its quota is used up
LOCK = threading.Lock()
CALLS = threading.BoundedSemaphore(3)  # slow AI replies may hold three of the server's eight threads, never all of them
POOL = ThreadPoolExecutor(8)
last = "not used yet"  # shown on /healthz, so a bad key is easy to spot


def enabled():
    return bool(os.environ.get("GEMINI_API_KEY"))


def within_limit(who, spend=False):
    """Is there quota left for this visitor? spend: a request is about to go out, so it counts."""
    with LOCK:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if used["day"] != today:
            used.update(day=today, count=0, by=Counter())
        if used["count"] >= DAILY_LIMIT or who is not None and used["by"][who] >= EACH:
            return False
        if spend:
            used["count"] += 1
            used["by"][who] += 1
        return True


def request(model, body, timeout):
    call = urllib.request.Request(
        f"{BASE}/models/{model}:generateContent",
        body,
        {"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    with urllib.request.urlopen(call, timeout=timeout) as response:
        parts = json.loads(response.read(200_000))["candidates"][0]["content"]["parts"]
    result = json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))
    result = json.loads(
        json.dumps(result, ensure_ascii=False).encode("utf-8", "ignore").decode()
    )  # half an emoji can't be stored
    if not isinstance(result, dict):
        raise ValueError("not an object")
    return result


def pause(error):
    """How long Google asks us to leave a model alone: seconds for the limit per minute, hours for the limit per day."""
    try:
        delay = re.search(r'"retryDelay": ?"(\d+)', error.read(4000).decode())
        return min(int(delay[1]) + 1, 3600)
    except (AttributeError, OSError, ValueError, TypeError):
        return 10


def ask(rules, payload, schema, who=""):
    """One question to Gemini. Returns its JSON, or None if no model gives a usable answer in time."""
    global last
    if not within_limit(who):
        last = "paused: daily limit reached"
        return None
    if not CALLS.acquire(blocking=False):
        return None
    try:
        body = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": rules}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseSchema": schema,
                    "thinkingConfig": {"thinkingLevel": "minimal"},
                },
            }
        ).encode()
        return first_answer(body, who)
    finally:
        CALLS.release()


def first_answer(body, who):
    global last
    stop, running, order = time.monotonic() + PATIENCE, {}, MODELS * 2
    while (left := stop - time.monotonic()) > 0 and (order or running):
        if order:
            model = order.pop(0)
            if resting.get(model, 0) <= time.monotonic() and within_limit(who, spend=True):
                running[POOL.submit(request, model, body, left)] = model
        if not running:
            continue
        done, _ = wait(running, timeout=min(HEDGE, left) if order else left, return_when=FIRST_COMPLETED)
        for job in done:
            model = running.pop(job)
            error = job.exception()
            if not error:
                last = "working"
                return job.result()
            code = getattr(error, "code", None)
            last = f"failed: {type(error).__name__} {code or ''}".strip()
            log.warning("Gemini %s: %s", model, last)
            if code == 429:
                resting[model] = time.monotonic() + pause(error)
            if code in (400, 401, 403):
                return None  # a wrong key stays wrong
    return None
