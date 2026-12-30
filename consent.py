"""Decides whether a message is a clear yes to exactly what was just asked. Nothing is booked, moved or cancelled without one.

It works the safe way round. The whole message has to be a known way of saying yes, from the first word to the last, and any
detail in it has to be the one that was shown. "Haan 3 pm is ok" is a yes to a visit at three. "Yes at 5", "ok let me ask my
husband" and "name sahi karo" are not, and neither is anything new. The AI's opinion never counts here.
"""

import re

import booking

KARO = r"(?:kar (?:do|de|dijiye|dijiyega|dena|lo|lijiye)|kar(?:do|o|na|dijiye|dena)|kr ?do|kro|krdijiye|kijiye|kijiyega|de do)"
KAREN = r"(?:कर (?:दो|दें|दीजिए|दीजिये|देना|लो)|करो|करें|कीजिए|कीजिये|करना)"
YES = [
    r"yes+",
    r"ye[ap]h?",
    r"yup",
    r"ya+",
    r"yea",
    r"sure",
    r"ok+",
    r"okay",
    r"oki",
    r"k",
    r"y",
    r"correct",
    r"right",
    r"perfect",
    r"absolutely",
    r"definitely",
    r"of course",
    r"fine",
    r"great",
    r"done",
    r"sounds good",
    r"looks good",
    r"all good",
    r"go ahead",
    r"please do",
    r"let'?s do it",
    r"let us do it",
    r"do it",
    r"that(?:'s| is|s) (?:right|fine|correct|perfect|good|great|ok|okay)",
    r"that works",
    r"works for me",
    r"haa?n",
    r"haa?n ?ji",
    r"ji(?: haa?n)?",
    r"ha",
    r"haa",
    r"bilkul",
    r"pakka",
    r"zaroor",
    r"(?:sab )?sahi hai",
    r"(?:sab )?th(?:ee|i|ea|)k(?: hai| h)?",
    r"all (?:correct|right|fine)",
    r"§ (?:is|are) (?:fine|ok|okay|good|perfect|great)",
    r"§ works",
    r"chalega",
    r"ho jayega",
    r"👍+",
    r"👌+",
    r"✅+",
    r"हाँ(?: जी)?",
    r"हां(?: जी)?",
    r"जी(?: हाँ| हां)?",
    r"ठीक(?: है)?",
    r"बिल्कुल",
    r"पक्का",
    r"सही है",
    r"चलेगा",
    r"ज़रूर",
    r"जरूर",
]
ACTIONS = {  # what else says yes to each question
    "book": [
        r"book(?: it| this| that)?(?: in)?",
        rf"book {KARO}",
        r"book (?:my|the) (?:visit|appointment|slot)",
        r"i(?:'d| would)? (?:want|like) to book(?: it)?",
        r"(?:i )?confirm(?:ed)?(?: it)?",
        rf"(?:confirm|final|pakka|fix) {KARO}",
        rf"{KARO}(?: book)?",
        rf"(?:बुक|कन्फर्म|पक्का) {KAREN}",
        KAREN,
    ],
    "move": [
        r"(?:move|shift|change)(?: it| this)?",
        rf"(?:move|shift|change|badal|confirm) {KARO}",
        r"badal (?:do|dijiye|dena|lo)",
        r"(?:i )?confirm(?:ed)?(?: it)?",
        KARO,
        rf"(?:बदल|कन्फर्म) (?:दो|दें|दीजिए|दीजिये|{KAREN})",
        KAREN,
    ],
    "cancel": [
        r"cancel(?: it| this| that)?",
        rf"cancel {KARO}",
        r"cancel (?:my|the|this|meri|mera|wo|woh) (?:visit|appointment|booking|slot)",
        rf"(?:meri |mera )?(?:visit|appointment|booking) cancel {KARO}",
        r"i (?:want|would like|'d like) to cancel(?: it)?",
        KARO,
        rf"(?:रद्द|कैंसिल|कैंसल) {KAREN}",
        KAREN,
    ],
    "coming": [
        r"(?:i(?:'ll| will|ll)|we(?:'ll| will)|will) (?:be there|come|be coming)",
        r"(?:i(?:'m| am)|we(?:'re| are)) coming",
        r"coming",
        r"on (?:my|our) way",
        r"(?:i(?:'ll| will) )?see you(?: then| there| tomorrow| soon)?",
        r"(?:main |mai |hum )?(?:zaroor )?aa? ?(?:raha|rahi|rahe) (?:hoon|hu|hun|hoo|hain|hai|h)",
        r"(?:main |mai |hum )?(?:zaroor )?(?:aaunga|aaungi|aunga|aungi|aayenge|aaenge|ayenge)",
        r"(?:मैं |हम )?आ (?:रहा|रही|रहे) (?:हूँ|हूं|हैं)",
        r"(?:मैं |हम )?(?:आऊँगा|आऊंगा|आऊँगी|आऊंगी|आएँगे|आएंगे)",
    ],
}
POLITE = [
    r"please",
    r"pls+",
    r"plz+",
    r"thank(?:s| you| u)(?: so much| very much| a lot)?",
    r"thx",
    r"ty",
    r"sir",
    r"mada?m",
    r"ma'?am",
    r"ji",
    r"bhai",
    r"bhaiya",
    r"didi",
    r"dear",
    r"doctor",
    r"team",
    r"acc?ha",
    r"ab",
    r"hai",
    r"h",
    r"is",
    r"it is",
    r"(?:is |are )?(?:ok|okay|fine|good|perfect|great|correct|right)(?: for me)?",
    r"works(?: for me)?",
    r"suits me",
    r"theek (?:hai|rahega)",
    r"अच्छा",
    r"धन्यवाद",
    r"शुक्रिया",
    r"जी",
    r"है",
    r"ठीक (?:है|रहेगा)",
    r"🙏+",
    r"😊+",
    r"🙂+",
]
LINK = [
    r"§",
    r"at",
    r"on",
    r"for",
    r"the",
    r"with",
    r"and",
    r"ko",
    r"§ (?:pe|par|पर)",
    r"ke",
    r"liye",
    r"saath",
    r"wal[ai]",
    r"को",
    r"के",
    r"लिए",
    r"साथ",
    r"वाला",
    r"वाली",
]  # § stands for a detail that matched
CANCEL_YES = [
    p
    for p in YES
    if p
    not in (
        r"fine",
        r"great",
        r"perfect",
        r"correct",
        r"right",
        r"(?:sab )?sahi hai",
        r"सही है",
        r"done",
        r"all (?:correct|right|fine)",
        r"§ (?:is|are) (?:fine|ok|okay|good|perfect|great)",
        r"§ works",
        r"all good",
        r"looks good",
        r"sounds good",
        r"works for me",
        r"that works",
    )
]


def grammar(action):
    yes = CANCEL_YES if action == "cancel" else YES
    core, rest = "|".join(yes + ACTIONS[action]), "|".join(yes + ACTIONS[action] + POLITE + LINK)
    lead = "|".join([r"acc?ha", r"अच्छा", r"oh", r"great", *LINK])
    return re.compile(rf"(?:(?:{lead}) )*(?:{core})(?: (?:{rest}))*")


GRAMMAR = {action: grammar(action) for action in ACTIONS}
NUMBER = re.compile(
    r"(\d{1,2})(?:[:.](\d\d))?\s*(?:(am|a\.m\.?|pm|p\.m\.?)|(baje|bje|o'?clock|बजे)|(st|nd|rd|th))?(?![\d\w])", re.I
)
PARTS = [
    (re.compile(r"\b(subah|morning)\b|सुबह", re.I), range(0, 12)),
    (re.compile(r"\b(dopahar|dopeher|afternoon|noon)\b|दोपहर", re.I), range(12, 16)),
    (re.compile(r"\b(shaam|sham|evening)\b|शाम", re.I), range(16, 24)),
]
MONTH = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|(जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई"
    r"|अगस्त|सितंबर|सितम्बर|अक्टूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर)",
    re.I,
)
HINDI_MONTHS = {
    "जनवरी": 1,
    "फ़रवरी": 2,
    "फरवरी": 2,
    "मार्च": 3,
    "अप्रैल": 4,
    "मई": 5,
    "जून": 6,
    "जुलाई": 7,
    "अगस्त": 8,
    "सितंबर": 9,
    "सितम्बर": 9,
    "अक्टूबर": 10,
    "नवंबर": 11,
    "नवम्बर": 11,
    "दिसंबर": 12,
    "दिसम्बर": 12,
}
DAY_WORDS = re.compile(
    r"\bday after tomorrow\b|\b(today|tomorrow|tmrw|tmr|kal|aaj|parso|parson)\b|कल|आज|परसों|"
    + "|".join(rf"(?:\b|(?=[\u0900-\u097F]))(?:{p})" for p in booking.WEEKDAYS),
    re.I,
)
# Questions that change nothing about the visit. Anything else gets its answer first, and the visit is shown again.
HARMLESS = re.compile(
    r"\b(hurt\w*|pain\w*|dard|how long|kitn[ai] (time|der)|how much|cost\w*|price|kitn[ae] (ka"
    r"|paise|lagega)|bring|carry|laana|lana|lekar|where|address|kahan|parking|upi|card|cash|pay"
    r"|pull|injection|numb|needles?|sit with|come (in )?with)\b|दर्द|कितना (समय|लगेगा)|कहाँ|पता"
    r"|लाना|इंजेक्शन",
    re.I,
)
UNSURE = re.compile(
    r"\b(other|another|else|different|option\w*|instead|aur|koi|chang\w*|cancel\w*|mov\w*|resched\w*"
    r"|badal\w*|who|why|kyu\w*|kaun\w*|but|lekin|magar|if|agar|first|pehle|wait|ruk\w*|maybe|shayad"
    r"|no|not|don'?t|dnt|can'?t|cant|cannot|won'?t|nahi|nahin|nai|na|mat|wrong|galat|later|baad"
    r"|when)\b"
    r"|और|कोई|क्यों|कौन|लेकिन|मगर|अगर|पहले|रुक|शायद|बदल|रद्द|कैंस|नहीं|नही|मत|गलत|ग़लत|बाद|कब",
    re.I,
)


def leftover(text, asked):
    """The message with every detail that matches what was asked turned into §. None if a detail is different."""
    text = " " + text.translate(booking.DIGITS).lower().replace("’", "'") + " "
    phone, hour = re.sub(r"\D", "", str(asked.get("phone") or ""))[-10:], asked.get("hour")
    day = booking.date.fromisoformat(str(asked["day"])) if asked.get("day") else None
    if phone:
        text = re.sub(rf"(?:\+?91[\s-]*)?{phone[:5]}[\s-]*{phone[5:]}", " § ", text)
    meant = booking.find_day(booking.tidy(text))
    if meant and meant != day:
        return None
    for m in MONTH.finditer(text):
        number = HINDI_MONTHS.get(m[2]) or [n.lower() for n in booking.MONTHS["en"]].index(m[1][:3]) + 1
        if not day or number != day.month:
            return None
    for pattern, hours in PARTS:
        if pattern.search(text) and hour not in hours:
            return None
        text = pattern.sub(" § ", text)
    for m in NUMBER.finditer(text):
        number, half, clock, nth = int(m[1]), (m[3] or "")[:1], m[4], m[5]
        month_next_to_it = MONTH.match(text[m.end() :].lstrip()) or re.search(
            rf"(?:{MONTH.pattern})\s*$", text[: m.start()], re.I
        )
        is_hour = (
            hour is not None
            and not nth
            and (half or clock or not month_next_to_it)
            and int(m[2] or 0) == 0
            and (
                number == hour
                and (hour < 13 or m[2])
                or number == (hour % 12 or 12)
                and half in ("", "a" if hour < 12 else "p")
            )
        )
        is_date = day is not None and number == day.day and (nth or month_next_to_it) and not (half or clock or m[2])
        if not (is_hour or is_date):
            return None
    text = DAY_WORDS.sub(" § ", MONTH.sub(" § ", NUMBER.sub(" § ", text)))
    if asked.get("service") in booking.SERVICES:
        text = re.sub(rf"(?:{booking.SERVICES[asked['service']]['match']})[\w\u0900-\u097F]*", " § ", text, flags=re.I)
    if asked.get("dentist") in booking.DENTISTS:
        text = re.sub(
            rf"(?:\b(?:dr|doctor)\b\.?\s*)?(?:{booking.DENTISTS[asked['dentist']]['match']})", " § ", text, flags=re.I
        )
    for word in re.findall(r"[\w'\u0900-\u097F]+", str(asked.get("name") or "").lower()):
        text = re.sub(rf"(?<![\w\u0900-\u097F]){re.escape(word)}(?![\w\u0900-\u097F])", " § ", text)
    return text


def is_yes(text, action, asked):
    """asked: the details that were shown, such as {"day": "2027-03-10", "hour": 15, "service": "cleaning"}."""
    rest = leftover(text.strip()[:300], asked)
    if rest is None or "?" in rest:
        return False
    rest = re.sub(r"(👍|👌|✅|🙏|😊|🙂)[\U0001F3FB-\U0001F3FF\uFE0F]?", r" \1 ", rest)
    rest = " ".join(re.sub(r"[^\w\s'§👍👌✅🙏😊🙂\u0900-\u097F]", " ", rest).split())
    if re.search(r"(^| )(ha ){2,}|(^| )(ha){2,}h?( |$)|^h[ae] h[ae]", rest + " "):  # laughing
        return False
    return len(rest.split()) <= 16 and bool(GRAMMAR[action].fullmatch(rest))


def is_yes_with_question(text, asked):
    """ "Yes pls. will it hurt?" books, and the question gets its answer. Only for booking, only after a real yes, only for questions that change nothing."""
    first, mark, rest = re.match(r"([^,.?!;।\n]*)([,.?!;।\n]*)(.*)", text.strip()[:500], re.S).groups()
    return bool(
        "?" not in mark
        and re.match(r"\W*(yes+|yeah|yep|yup|haa?n|ji haa?n|book it|हाँ|हां|जी हाँ)(?![\w\u0900-\u097F])", first, re.I)
        and is_yes(first, "book", asked)
        and HARMLESS.search(rest)
        and not UNSURE.search(rest)
        and not booking.read(rest).any()
    )
