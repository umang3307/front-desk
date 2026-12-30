"""The same receptionist on WhatsApp, through Meta's official Cloud API. Off unless WHATSAPP_TOKEN is set."""

import hashlib
import hmac
import json
import logging
import os
import re
import urllib.error
import urllib.request

log = logging.getLogger("front-desk")
last = ""  # how the latest message went: "working", or Meta's reason it didn't arrive. Shown on /healthz
BASE = os.environ.get("WHATSAPP_BASE_URL", "https://graph.facebook.com/v23.0")


def setting(name):
    return os.environ.get(f"WHATSAPP_{name}", "").strip()


def enabled():
    return all(setting(n) for n in ("TOKEN", "PHONE_ID", "APP_SECRET", "VERIFY_TOKEN"))


def genuine(body, signature):
    """Meta signs every message with the app's secret, so nobody else can pretend to be a patient."""
    expected = "sha256=" + hmac.new(setting("APP_SECRET").encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), (signature or "").encode())


def send(to, content):
    request = urllib.request.Request(
        f"{BASE}/{setting('PHONE_ID')}/messages",
        json.dumps({"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **content}).encode(),
        {"Content-Type": "application/json", "Authorization": f"Bearer {setting('TOKEN')}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()
        return True
    except urllib.error.HTTPError as error:
        try:
            problem(json.loads(error.read(20_000))["error"])
        except (ValueError, KeyError, TypeError, OSError):
            problem({"code": error.code, "message": "Meta refused the message"})
        return False
    except Exception as error:
        problem({"message": f"Meta could not be reached ({type(error).__name__})"})
        return False


def problem(error):
    """Keeps Meta's own reason, so a missing message can be explained. Never the patient's number or words."""
    global last
    error = error if isinstance(error, dict) else {}
    code = error.get("code") if isinstance(error.get("code"), int) else ""
    reason = " ".join(str(error.get("message") or error.get("title") or "no reason given").split())
    last = f"{code} {re.sub(r'[0-9]{7,}', '...', reason)[:200]}".strip()
    log.warning("WhatsApp message not delivered: %s", last)


def note(update):
    """Meta says "accepted" at once and reports the delivery, or why it failed, later in the same webhook as the messages."""
    global last
    for entry in update.get("entry") or []:
        for change in entry.get("changes") or []:
            for status in (change.get("value") or {}).get("statuses") or []:
                if status.get("status") == "failed":
                    problem((status.get("errors") or [{}])[0])
                elif status.get("status") in ("delivered", "read"):
                    last = "working"  # an old problem is over


def message(reply):
    """WhatsApp shows up to three buttons, or a list of up to ten rows."""
    text, chips = reply["text"], (reply.get("chips") or [])[:10]
    if not chips or len(text) > 1000:
        return {"type": "text", "text": {"body": text[:4000]}}
    if len(chips) <= 3 and all(len(c["label"]) <= 20 for c in chips):
        action = {"buttons": [{"type": "reply", "reply": {"id": c["send"][:200], "title": c["label"]}} for c in chips]}
        return {"type": "interactive", "interactive": {"type": "button", "body": {"text": text}, "action": action}}
    rows = [{"id": c["send"][:200], "title": c["label"][:24]} for c in chips]
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": text},
            "action": {
                "button": "विकल्प" if re.search(r"[\u0900-\u097F]", text) else "Choose",
                "sections": [{"rows": rows}],
            },
        },
    }


def deliver(to, replies):
    """Returns False if any part didn't arrive."""
    return all([send(to, message(reply)) for reply in replies])


def read(update):
    """Yields (message id, sender, text, button label) for every text or button press in Meta's payload."""
    for entry in update.get("entry") or []:
        for change in entry.get("changes") or []:
            for item in (change.get("value") or {}).get("messages") or []:
                sender, kind = item.get("from"), item.get("type")
                if (
                    not isinstance(sender, str)
                    or not re.fullmatch(r"\d{6,15}", sender, re.ASCII)
                    or not isinstance(item.get("id"), str)
                ):
                    continue
                if kind == "text":
                    text = str((item.get("text") or {}).get("body", "")).strip()[:500]
                    if text.startswith("/"):
                        text = text.lstrip("/ ")
                    if text:
                        yield item["id"], sender, text, None
                elif kind == "interactive":
                    press = item["interactive"].get("button_reply") or item["interactive"].get("list_reply") or {}
                    if press.get("id"):
                        yield item["id"], sender, str(press["id"])[:200], str(press.get("title", ""))[:60]
                else:
                    yield item["id"], sender, "", None  # a photo or voice note
