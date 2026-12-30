"""Reads dates, times, names and numbers out of ordinary messages, in English, Hindi and Hinglish.

Plain code, not AI: a booking must never be improvised.
"""

import difflib
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Kolkata")
SERVICES = {
    "checkup": {
        "en": "Check-up",
        "hi": "जाँच",
        "hl": "Check-up",
        "match": r"check ?-?up|consult|jaanch|dikhana|जाँच|जांच|चेकअप|दिखाना",
    },
    "cleaning": {
        "en": "Teeth cleaning",
        "hi": "दाँतों की सफ़ाई",
        "hl": "Teeth cleaning",
        "match": r"\bclean|scaling|\bsafai|\bsaaf|सफाई|सफ़ाई|साफ|साफ़",
    },
    "filling": {
        "en": "Filling",
        "hi": "फ़िलिंग",
        "hl": "Filling",
        "match": r"\bfilling|cavit|\bkee?da\b|कीड़ा|कीड|फिलिंग|फ़िलिंग|कैविटी",
    },
    "whitening": {"en": "Whitening", "hi": "दाँत सफ़ेद करना", "hl": "Whitening", "match": r"whiten|bleach|सफेद|सफ़ेद"},
}
# Reception can also write these in. In the chat they start with a check-up, because the dentist has to look first.
AT_THE_DESK = {
    "root-canal": "Root canal",
    "crown": "Crown",
    "removal": "Tooth removal",
    "braces": "Braces",
    "follow-up": "Follow-up",
}
PHONE_SHOWN = os.environ.get("CLINIC_PHONE", "020 0000 0142")  # the demo number can't belong to anybody


REASONS = {
    "Root canal": r"root ?canal|\brct\b|रूट कैनाल",
    "Braces": r"\bbrac(es|is)\b|aligner|\btaar\b|ब्रेसेस|ब्रेसिस",
    "Crown": r"\bcrown|\bcap\b|क्राउन",
    "Tooth removal": r"extract|removal|wisdom|nikalwa|निकलवा",
    "Implant": r"implant|इम्प्लांट",
}


def find_reason(text):
    """What a check-up is really about, so the dentist knows before the patient sits down."""
    return next((name for name, pattern in REASONS.items() if re.search(pattern, text, re.I)), "")


def service_name(service, lang="en"):
    return SERVICES[service][lang] if service in SERVICES else AT_THE_DESK.get(service, "")


# Who works here, and on which days (0 is Monday). Add a line for another dentist or chair, and the diary gets another column.
# The first one free is booked, unless the patient asks for somebody.
DENTISTS = {
    "isha": {
        "en": "Dr. Isha Rao",
        "hi": "डॉ. ईशा राव",
        "hl": "Dr. Isha Rao",
        "days": range(7),
        "match": r"\bisha\b|\bdr\.? rao\b|ईशा",
    },
    "kabir": {
        "en": "Dr. Kabir Sen",
        "hi": "डॉ. कबीर सेन",
        "hl": "Dr. Kabir Sen",
        "days": range(6),
        "match": r"\bkabir\b|\bdr\.? sen\b|कबीर",
    },
}
DAYS = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
}
DAYS["hl"] = DAYS["en"]
WEEKDAYS = [
    r"mon(day)?\b|som(v|w)aa?r|सोमवार|मंडे",
    r"tue(s|sday)?\b|mangal(v|w)aa?r|मंगलवार|मंगळवार|ट्यूसडे",
    r"wed(nesday|s)?\b|budh(v|w)aa?r|बुधवार|वेडनेसडे",
    r"thu(rs|rsday|r)?\b|guru(v|w)aa?r|गुरुवार|थर्सडे",
    r"fri(day)?\b|shukra?(v|w)aa?r|jumma|शुक्रवार|फ्राइडे",
    r"sat(urday)?\b|shani(v|w)aa?r|शनिवार|सैटरडे",
    r"sun(day)?\b|ravi(v|w)aa?r|it(v|w)aa?r|रविवार|इतवार|संडे",
]
MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
}
MONTHS["hl"] = MONTHS["en"]
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# How people really type. Checked word by word, before anything else looks at the message.
SPELLINGS = {
    "u": "you",
    "ur": "your",
    "r": "are",
    "pls": "please",
    "plz": "please",
    "tmrw": "tomorrow",
    "tmr": "tomorrow",
    "tom": "tomorrow",
    "2moro": "tomorrow",
    "2mrw": "tomorrow",
    "appt": "appointment",
    "apt": "appointment",
    "eve": "evening",
    "wanna": "want to",
    "n": "and",
    "whats": "what is",
    "hows": "how is",
    "thx": "thanks",
    "cud": "could",
    "wat": "what",
    "abt": "about",
    "hw": "how",
    "mch": "much",
    "shaam": "evening",
    "sham": "evening",
    "subah": "morning",
    "dopahar": "afternoon",
    "dopeher": "afternoon",
    "aaj": "today",
    "abhi": "now",
    "parso": "day after tomorrow",
    "parson": "day after tomorrow",
    "udya": "tomorrow",
    "cn": "can",
    "cme": "come",
    "avail": "available",
    "sakali": "morning",
    "sandhyakali": "evening",
    "dupari": "afternoon",
    "yeu": "aana",
    "kiti": "kitna",
    "dukhat": "dard",
    "dat": "dant",
    "patta": "address",
    "kidhar": "kahan",
    "avto": "aana",
    "chalu": "open",
    "suru": "open",
    "baj": "baje",
    "उद्या": "कल",
    "वाजता": "बजे",
    "संध्याकाळी": "शाम",
    "सकाळी": "सुबह",
}
KEYWORDS = (
    "tomorrow appointment evening morning afternoon cleaning whitening filling reschedule cancel checkup consultation today booking "
    "monday tuesday wednesday thursday friday saturday sunday"
).split()
REAL_WORDS = {
    "calling",
    "falling",
    "feeling",
    "killing",
    "willing",
    "billing",
    "filing",
    "learning",
    "leaning",
    "warning",
    "looking",
    "cooking",
    "mooning",
    "cleaner",
}

PHONE = re.compile(
    r"(?<![0-9])(?:\+?91[\s-]?|0)?([6-9][0-9]{4}[\s-]?[0-9]{5}|[6-9][0-9]{2}[\s-][0-9]{3}[\s-][0-9]{4})(?![0-9])"
)
CLOCK = re.compile(
    r"(?<![0-9₹.,/])([0-9]{1,2})(?:[:.]([0-5][0-9]))?(?![0-9])\s*(a\.?m\.?\b|p\.?m\.?\b|baje|bje"
    r"|बजे|o'?clock)?",
    re.I,
)
NOT_A_TIME = re.compile(
    r"\s*(years?|yrs?|yr|saal|साल|months?|minutes?|mins?|teeth|tooth|visits?|people|rupees|rs\b"
    r"|k\b|(th|st|nd|rd)\b|%|/)",
    re.I,
)
ANY = re.compile(
    r"\bwhichever\b|\b(any ?time|any ?day|anything|earliest|soonest|whenever|asap|first (one|available)|koi bhi"
    r"|kabhi bhi)\b|कभी भी|कोई भी|सबसे पहले",
    re.I,
)
YES = re.compile(
    r"^\W*(yes|yep|yeah|yup|ya|sure|ok(ay)?|correct|right|confirm(ed)?|please do|go ahead|book it"
    r"|haa?n|ha|ji|theek hai|thik hai|done|y|हाँ|हां|जी|ठीक है|हो|चालेल)\b.{0,30}$|^\W*(हाँ|हां"
    r"|जी|ठीक है|हो|चालेल)",
    re.I,
)
REFUSES = re.compile(
    r"\b(no|nope|nah|not|don'?t|do not|never|never ?mind|leave it|keep|nahi|nahin|mat|wait|later"
    r"|stop)\b|नहीं|नही|नको|मत|रहने",
    re.I,
)
NO = re.compile(r"^\W*(no|nope|nah|not (now|yet|correct|right)|wrong|nahi|नहीं|नको)\b.{0,30}$|^\W*(नहीं|नको)", re.I)
STOP = re.compile(
    r"\b(stop|cancel|never ?mind|forget it|leave it|quit|rehne do|nahi chahiye)\b|रद्द|रहने दो"
    r"|रोक|कैंसिल|कैंसल|कैन्सल",
    re.I,
)
CHANGE = re.compile(
    r"\b(change|edit|fix|wrong|different|another|other|badal\w*)\b.{0,15}\b(service|treatment|day"
    r"|date|time|name|number|phone|din|samay|naam)\b",
    re.I,
)
SAYS_TIME = re.compile(
    r"(\bat|@|\bby|around|about|till|until|after|before|post|tomorrow|today|kal|[a-z]{3}day|कल|आज)\s*$", re.I
)
CLOSED = {(1, 26), (8, 15), (10, 2)}  # month, day. The holidays page in kb/ says the same, and a test checks it.
NAMED_DAYS = {
    r"new ?year'?s? eve": (12, 31),
    r"new ?year": (1, 1),
    r"republic day": (1, 26),
    r"independence day": (8, 15),
    r"gandhi jayanti": (10, 2),
    r"christmas|x-?mas": (12, 25),
    r"नए साल|नया साल": (1, 1),
    r"गणतंत्र दिवस": (1, 26),
    r"स्वतंत्रता दिवस": (8, 15),
    r"गांधी जयंती|गाँधी जयंती": (10, 2),
    r"क्रिसमस": (12, 25),
}
CHECKUP_FIRST = re.compile(r"root ?canal|\brct\b|\bbraces?\b|aligner|रूट कैनाल|ब्रेसेस|अलाइनर", re.I)
NOT_NAMES = set(
    """yes yeah yep no nope ok okay sure book booking it please pls confirm cancel stop wait what why how when where who which hi hello hey hii
done same change time day date name number phone mobile call me my is am are the a an and or not coming come want need looking having have has in at on for to
from with you your available free tomorrow today morning evening afternoon now later after before first cleaning whitening filling checkup check up
appointment visit doctor dentist dr clinic tooth teeth pain haan han ha ji nahi nai kya hai hain ho mera meri naam mujhe kal aana baje thanks thank
good great nice cool help actually sorry one two only this that there here very much sir madam bhaiya didi both it's its
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december
free any anytime earliest soonest wrong correct right different another other new old full don't dont can't cant will would should could does did
not? pregnant diabetic nervous scared asking urgent hurting coming patient
हाँ हां जी नहीं है हूँ बुक करें रद्द मेरा नाम क्या कल आज""".split()
)
EXPLICIT_NAME = re.compile(
    r"(?:\b(?:name is|name's|name:|myself|mera naam)|मेरा नाम|माझे नाव)\s*:?\s*([^\d,!?\n;|]+)", re.I
)
# Only read as a name when we have just asked for one: "I am pregnant" is not somebody called Pregnant.
LEAD_IN = re.compile(
    r"^\W*(?:(?:it'?s|this is|i am|i'm|name|naam|नाम|put it under|under|for|patient(?: is)?)\b\s*:?\s*)*"
    r"(?:(?:my|mera|meri|मेरी|मेरा)\s+)?(?:(?:wife|husband|son|daughter|mother|father|mom|mum|dad"
    r"|beta|beti|friend)\b\W*)?",
    re.I,
)


def now():
    return datetime.now(ZONE)


def hours(day):
    if (day.month, day.day) in CLOSED:
        return range(0)
    return range(10, 14) if day.weekday() == 6 else range(10, 19)


def works(dentist, day):
    return day.weekday() in DENTISTS[dentist]["days"]


def find_dentist(text):
    return next((k for k, d in DENTISTS.items() if re.search(d["match"], text, re.I)), None)


def show_day(day, lang):
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{DAYS[lang][day.weekday()]}, {day.day} {MONTHS[lang][day.month - 1]}"


PARTS = {"hi": ("सुबह", "दोपहर", "शाम", "बजे"), "hl": ("subah", "dopahar", "shaam", "baje")}


def show_time(hour, lang):
    if lang == "en":
        return f"{hour % 12 or 12} {'am' if hour < 12 else 'pm'}"
    morning, noon, evening, clock = PARTS[lang]
    return f"{morning if hour < 12 else noon if hour < 16 else evening} {hour % 12 or 12} {clock}"


def open_slots(day, taken):
    current = now()
    if day < current.date():
        return []
    return [h for h in hours(day) if h not in taken and (day > current.date() or h > current.hour)]


def tidy(text):
    """Lower case, everyday spellings expanded, and near-misses of booking words corrected."""
    text = re.sub(r"\b[0-9]{1,2}\s*(?:yrs?|years?|saal|months?)[\s-]*(?:olds?|ka|ki)\b", " child ", text, flags=re.I)
    words = []
    for word in re.findall(r"\s+|[^\s]+", text.translate(DIGITS).lower()):
        core = word.strip(".,!?'\"()")
        fixed = SPELLINGS.get(core, core)
        if (
            fixed == core
            and len(core) > 4
            and core.isascii()
            and core.isalpha()
            and core not in KEYWORDS
            and core not in REAL_WORDS
        ):
            close = difflib.get_close_matches(core, KEYWORDS, n=1, cutoff=0.82)
            fixed = close[0] if close else core
        words.append(word.replace(core, fixed, 1) if core else word)
    return "".join(words)


def find_service(text):
    text = NOT_THAT.sub(" ", text)
    return next((k for k, s in SERVICES.items() if re.search(s["match"], text, re.I)), None)


NOT_THAT = re.compile(  # "cleaning nahi, check-up karna hai": the first one is what they don't want
    r"\b(?:check-?up|cleaning|scaling|filling|whitening|safai) (?:nahi+n?|nai)\b|\b(?:not|instead of|don'?t want|don'?t need) (?:a |the |any )?(?:check-?up|cleaning|scaling|filling|whitening)\b"
    r"|(?:चेकअप|चेक-अप|क्लीनिंग|सफ़ाई|सफाई|फिलिंग) नहीं",
    re.I,
)


def find_services(text):
    """Every treatment they mention, in the order they mention it."""
    text = NOT_THAT.sub(" ", text)
    found = [(m.start(), key) for key, s in SERVICES.items() if (m := re.search(s["match"], text, re.I))]
    return [key for _, key in sorted(found)]


HINDI_WORDS = set(
    """hai hain hu hoon ho kya kyu kyun kitna kitne kitni mujhe mera meri mere hume humko aap aapka aapke apka apke tum chahiye karna karwana karwani karwane karo kardo kare karein karte
kal aaj parso subah shaam dopahar baje aana aaun aau jana nahi nahin mat ke ka ki ko se mein par aur bhi toh haan ji bhaiya bhai didi dard dikhana dikhani lagta lagega milega kab kahan kidhar kaise kaun wala wali
raha rahi gaya gayi sakta sakte sakti thoda bahut abhi phir accha acha theek thik batao bataiye bolo yaar beta beti bacche bachche dant daant saaf safai khula band hota hoti""".split()
)


def tongue(text, last="en"):
    """The language they are writing in: en, hi or hl (Hinglish). A bare name, number or "ok" says nothing, so the last one stands."""
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    hindi = sum(w in HINDI_WORDS for w in words)
    if hindi >= 2 or hindi and (len(words) <= 4 or last == "hl"):
        return "hl"
    return last if len(words) < 3 else "en"


def find_phone(text):
    found = PHONE.search(text.translate(DIGITS))
    return re.sub(r"[^0-9]", "", found[1]) if found else None


def find_day(text):
    """The date they mean, whether or not the clinic is open that day."""
    today = now().date()
    # "since yesterday", "kal se dard hai": about the past, not a day to book
    text = re.sub(
        r"\b(since|from) (yesterday|last \w+|\w+day)\b|\blast (night|week|month|time)\b|\bkal (se|raat"
        r"|rat)\b|कल (से|रात)|कालपासून",
        " ",
        text,
    )
    if re.search(r"day after tomorrow|परसों", text):
        return today + timedelta(2)
    if re.search(r"\btomorrow\b|\bkal\b|(?<![\u0900-\u097F])कल(?![\u0900-\u097F])", text):
        return today + timedelta(1)
    if re.search(
        r"\b(today|tonight|asap|right away|right now|(come|in|visit|free|aana|aa jaun|available) now)\b|आज|अभी", text
    ):
        return today
    for pattern, (month, number) in NAMED_DAYS.items():
        if re.search(pattern, text):
            day = date(today.year, month, number)
            return day if day >= today else date(today.year + 1, month, number)
    written = re.search(
        r"\b([0-3]?[0-9])(?:st|nd|rd|th)?\s*(?:of\s*)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", text
    ) or re.search(r"\b([0-3]?[0-9])/([01]?[0-9])\b", text)
    if written:
        month = int(written[2]) if written[2].isdecimal() else [m.lower() for m in MONTHS["en"]].index(written[2]) + 1
        for year in (today.year, today.year + 1):
            try:
                day = date(year, month, int(written[1]))
            except ValueError:
                return None
            if day >= today:
                return day
    for n, pattern in enumerate(WEEKDAYS):
        if re.search(rf"(?:\b|(?=[\u0900-\u097F]))(?:{pattern})", text):
            ahead = (n - today.weekday()) % 7
            return today + timedelta(7 if ahead == 0 and re.search(r"\b(next|agle|agli)\b|अगले|पुढच्या", text) else ahead)
    return None


def find_time(text, bare=False):
    """Returns (hour, earliest, latest). A plain "5" only counts as a time when we asked for one."""
    low, high = 0, 24
    if re.search(r"\bmorning\b|सुबह", text):
        high = 12
    elif re.search(r"\bafternoon\b|दोपहर", text):
        low, high = 12, 16
    elif re.search(r"\b(evening|tonight)\b|शाम", text):
        low = 16
    spoken = list(CLOCK.finditer(text))
    if len(spoken) > 1 and re.search(r"\b(ok|okay|then|instead|no|nahi|booked|taken|busy)\b", text):
        spoken.reverse()  # "11 is booked? ok 10 then"
    for found in spoken:
        hour, minute, half = int(found[1]), int(found[2] or 0), (found[3] or "").replace(".", "").lower()
        before = text[: found.start()]
        if (
            hour > 23
            or NOT_A_TIME.match(text, found.end())
            or not (half or found[2] or bare or SAYS_TIME.search(before) or low or high < 24)
        ):
            continue
        if half == "pm" and hour < 12 or half != "am" and hour < 8 and high != 12 or low >= 12 and hour < 12:
            hour += 12
        if (
            re.search(r"\b(after|post)\s*$", before)
            or re.match(r"\s*(ke baad|के बाद|onwards|\+)", text[found.end() :])
            or minute
        ):
            return None, hour + (1 if minute else 0), 24
        if re.search(r"\b(before|by)\s*$", before) or re.match(r"\s*(se pehle|से पहले)", text[found.end() :]):
            return None, low, hour
        return hour, 0, 24
    return None, low, high


def clean_name(raw):
    words = (
        re.sub(r"\b(hai|h|and|my|mobile|phone|number|no|contact|ph)\b.*$|है.*$", "", raw.strip(), flags=re.I)
        .strip(" .,:-।")
        .split()
    )
    ok = 1 <= len(words) <= 4 and all(
        re.fullmatch(r"[^\W\d_][\w'’.\-\u0900-\u097F]*", w) and w.lower().strip(".") not in NOT_NAMES for w in words
    )
    name = " ".join(w.capitalize() if w.islower() else w for w in words)
    return name if ok and 2 <= len(name) <= 60 else None


NAME_FIX = re.compile(
    r"\b(?:naam|name|spelling|नाम)\b.{0,30}?[^\W\d_]{2,} (?:nahi+n?|nai|not|नहीं),? ((?:[^\W\d_]+ ?){1,3}?)"
    r"(?= ?(?:likh|hai\b|h\b|kar\b|please|pls|लिख|है|कर)|[,.!]|$)",
    re.I,
)


NAME_WRONG = re.compile(
    r"\b(?:naam|name|spelling|नाम)\b[^,.:]{0,12}(?:galat|wrong|incorrect|गलत|ग़लत)[^,.:\-]{0,20}[,.:\-] ?(?:it'?s |it is |sahi (?:naam )?|correct (?:name )?(?:is )?)?((?:[^\W\d_]+ ?){1,3}?)(?: ?\b(?:hai|h|likho|likh do|है))?\W*$",
    re.I,
)


def corrected_name(text):
    """The right name, when they say the one we have is wrong: "Asha nahi, Usha Kulkarni likho", "naam galat hai, Usha"."""
    fixed = NAME_FIX.search(text) or NAME_WRONG.search(text)
    return clean_name(fixed[1]) if fixed else None


def find_name(text, expected=False):
    if NAME_FIX.search(text) or NAME_WRONG.search(text):
        return corrected_name(text)
    said = EXPLICIT_NAME.search(text)
    if said and (name := clean_name(said[1])):
        return name
    number = PHONE.search(text.translate(DIGITS))
    if number and not expected:  # "tomorrow 5pm, Asha Verma 98765 43210"
        part = re.split(r"[,.;:|\n]", text[: number.start()].rstrip(" ,.;:-|\n"))[-1].strip()
        name = clean_name(part)
        if name and all(w[0].isupper() or not w[0].isascii() for w in part.split()):
            return name
    if not expected or "?" in text:
        return None
    rest = PHONE.sub(" ", text.translate(DIGITS))
    rest = re.sub(r"[,;:|\n]+", " ", rest).strip()
    return clean_name(LEAD_IN.sub("", rest)) or clean_name(rest)


@dataclass
class Details:
    service: str | None = None
    day: date | None = None
    hour: int | None = None
    low: int = 0
    high: int = 24
    name: str | None = None
    phone: str | None = None
    checkup_first: bool = False
    dentist: str | None = None

    @property
    def when(self):
        return self.day is not None or self.hour is not None or self.low > 0 or self.high < 24

    def any(self):
        return bool(self.service or self.when or self.name or self.phone)


def read(text, expecting=None):
    """Everything about a booking that this message contains."""
    plain = PHONE.sub(" ", tidy(text))
    hour, low, high = find_time(plain, bare=expecting == "time")
    service = find_service(plain)
    first = not service and bool(CHECKUP_FIRST.search(plain))
    return Details(
        "checkup" if first else service,
        find_day(plain),
        hour,
        low,
        high,
        find_name(text, expecting == "name"),
        find_phone(text),
        first,
        find_dentist(plain),
    )
