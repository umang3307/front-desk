"""The same receptionist on Telegram. Off unless TELEGRAM_BOT_TOKEN is set."""

import hashlib
import json
import logging
import os
import threading
import urllib.request

log = logging.getLogger("front-desk")
BASE = os.environ.get("TELEGRAM_BASE_URL", "https://api.telegram.org")
username = ""  # filled in once Telegram confirms the token


def token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def secret():
    """Telegram repeats this back on every call, which proves the call came from Telegram."""
    return hashlib.sha256(f"front-desk:{token()}".encode()).hexdigest()


def call(method, **data):
    request = urllib.request.Request(
        f"{BASE}/bot{token()}/{method}", json.dumps(data).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)["result"]
    except Exception as error:  # never log the address: it contains the token
        log.warning("Telegram %s failed: %s %s", method, type(error).__name__, getattr(error, "code", ""))
        return None


def connect(url):
    """Tell Telegram where to deliver messages."""
    global username
    me = call("getMe")
    if me and call(
        "setWebhook",
        url=f"{url.rstrip('/')}/hooks/telegram",
        secret_token=secret(),
        allowed_updates=["message", "callback_query"],
    ):
        username = me["username"]


def start():
    url = os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL")
    if token() and url:
        threading.Thread(target=connect, args=(url,), daemon=True).start()


def deliver(chat, replies):
    """Returns False if any part didn't arrive."""
    sent = True
    for reply in replies:
        text = reply["text"]
        if reply.get("source"):
            text += f"\n\n📄 {reply['source']['title']}"
        chips = reply.get("chips") or []
        # Telegram allows 64 bytes per button, so rows of two keep the labels readable.
        rows = [
            [{"text": c["label"], "callback_data": c["send"]} for c in chips[i : i + 2]]
            for i in range(0, len(chips), 2)
        ]
        sent = (
            bool(
                call(
                    "sendMessage",
                    chat_id=chat,
                    text=text,
                    **({"reply_markup": {"inline_keyboard": rows}} if rows else {}),
                )
            )
            and sent
        )
    return sent


def read(update):
    """Returns (chat id, text, button label) for a private message or button press, otherwise None."""
    press = update.get("callback_query")
    message = (press or {}).get("message") if press else update.get("message")
    if not isinstance(message, dict) or message.get("chat", {}).get("type") != "private":
        return None
    chat = message["chat"]["id"]
    if not press:
        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        text = text.strip()[:500]
        return chat, text if text.startswith("/start") else text.lstrip("/ ") or "hello", None
    call("answerCallbackQuery", callback_query_id=press["id"])
    send = press.get("data") or ""
    keys = [k for row in message.get("reply_markup", {}).get("inline_keyboard", []) for k in row]
    return chat, send[:500], next((k["text"] for k in keys if k.get("callback_data") == send), send)
