"""The appointment conversation. Plain code, not AI: a booking must never be improvised."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Kolkata")
SERVICES = {
    "checkup": {"en": "Check-up", "hi": "जाँच", "match": r"check|consult|jaanch|जाँच|जांच|चेकअप"},
    "cleaning": {"en": "Teeth cleaning", "hi": "दाँतों की सफ़ाई", "match": r"clean|scal|safai|सफाई|सफ़ाई|साफ"},
    "filling": {"en": "Filling", "hi": "फ़िलिंग", "match": r"fill|cavity|फिलिंग|फ़िलिंग|कैविटी"},
    "whitening": {"en": "Whitening", "hi": "दाँत सफ़ेद करना", "match": r"whit|सफेद|सफ़ेद"},
}
DAYS = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
}
ROMAN = ["somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar"]
MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "hi": "जन फ़र मार्च अप्रैल मई जून जुल अग सित अक्टू नव दिस".split(),
}
WANTS = re.compile(r"\b(book|booking|appointment|slot|schedule|come in|see (the|a) (dentist|doctor))\b|अपॉइंटमेंट|अपॉइन्टमेंट|बुक", re.I)
NOT_BOOKING = re.compile(r"cancel|reschedul|postpone|change|move|refund|bring|carry|miss(ed)?\b|रद्द|कैंसिल|बदल|लाना", re.I)
STOP = re.compile(r"^\s*(stop|cancel|never ?mind|exit|quit|no thanks|not now|रहने दो|रद्द|रद्द करें)\W*$", re.I)
YES = re.compile(r"^\s*(yes|yeah|yep|confirm|ok|okay|sure|haan|ha|ji|हाँ|हां|जी|पुष्टि करें|पक्का करें)\b|^\s*(हाँ|हां|जी|पुष्टि)", re.I)


def now():
    return datetime.now(ZONE)


def hours(day):
    return range(10, 14) if day.weekday() == 6 else range(10, 19)


def wants_booking(text):
    return bool(WANTS.search(text)) and not NOT_BOOKING.search(text)


def find_service(text):
    return next((k for k, s in SERVICES.items() if re.search(s["match"], text, re.I)), None)


def show_day(day, lang):
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{DAYS[lang][day.weekday()]}, {day.day} {MONTHS[lang][day.month - 1]}"


def show_time(hour, lang):
    if lang == "hi":
        part = "सुबह" if hour < 12 else "दोपहर" if hour < 16 else "शाम"
        return f"{part} {hour if hour <= 12 else hour - 12} बजे"
    return f"{hour if hour <= 12 else hour - 12} {'am' if hour < 12 else 'pm'}"


def open_slots(day, taken):
    current = now()
    return [h for h in hours(day) if h not in taken and (day > current.date() or h > current.hour)]


def find_day(text, days):
    low, today = text.lower(), now().date()
    wanted = None
    if re.search(r"day after tomorrow|parso|परसों", low):
        wanted = today + timedelta(2)
    elif re.search(r"tomorrow|\bkal\b|कल", low):
        wanted = today + timedelta(1)
    elif re.search(r"\btoday\b|\baaj\b|आज", low):
        wanted = today
    if wanted:
        return wanted if wanted in days else None
    for day in days:
        n = day.weekday()
        if any(name in low for name in (DAYS["en"][n].lower(), DAYS["hi"][n], ROMAN[n])):
            return day
    return None


def find_hour(text, slots):
    low = text.lower()
    found = re.search(r"\b(\d{1,2})(?:[:.](\d\d))?\s*(am|pm|baje|बजे)?", low)
    if not found or int(found[2] or 0):
        return None
    hour = int(found[1])
    if found[3] == "pm" and hour < 12:
        hour += 12
    elif found[3] != "am" and hour < 8:
        hour += 12  # "at 3" can only mean the afternoon here
    return hour if hour in slots else None


def find_phone(text):
    digits = re.sub(r"\D", "", text.translate(str.maketrans("०१२३४५६७८९", "0123456789")))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def find_name(text):
    name = re.sub(r"^\s*(my name is|i am|i'm|this is|mera naam|मेरा नाम)\s+|\s+(hai|है)\s*[।.]?\s*$", "", text.strip(), flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" .।")
    ok = 2 <= len(name) <= 60 and "?" not in name and not re.search(r"\d|[<>{}@/\\]", name) and len(name.split()) <= 5
    return name if ok else None
