"""Rules that run before any search or AI model, so they can't be talked around."""

import re

EMERGENCY = re.compile(
    r"can'?t breathe|cannot breathe|trouble breathing|difficulty breathing|breathing problem|can'?t swallow"
    r"|unconscious|fainted|passed out|chok(e|ing)|won'?t stop bleeding|(bleeding|blood).{0,25}(not"
    r"|won'?t|isn'?t|doesn'?t).{0,8}stop"
    r"|(heavy|lot of|non ?stop) bleeding|(swelling|swollen).{0,25}(eye|neck|throat|face|tongue)"
    r"|(face|neck|throat|eye|tongue|lips?).{0,25}(swol+en|swelling|closing)"
    r"|\bstill bleeding|bleed\w*.{0,20}\b(a lot|heavily|badly|for hours|since|continuous\w*)|\b(a lot of"
    r"|too much|so much) blood"
    r"|khoon.{0,25}(bahut|zyada|nikal|aa raha|beh)|(bahut|zyada).{0,12}khoon|(बहुत|ज़्यादा|ज्यादा).{0,12}खून"
    r"|खून.{0,12}(बहुत|निकल|बह)|रक्त.{0,20}(थांबत|वाहत)"
    r"|saans nahi|khoon.{0,20}(band|ruk).{0,10}nahi|khoon.{0,20}nahi (ruk|band)"
    r"|सांस|साँस|बेहोश|खून.{0,25}(नहीं|बंद|रुक)|(चेहरा|चेहरे|गला|गले|आँख|आंख).{0,20}(सूज|सूजन)",
    re.I,
)

MEDICAL = re.compile(
    r"\b(dose|dosage|antibiotics?|painkillers?|pain killers?|ibuprofen|paracetamol|amoxicillin"
    r"|metronidazole|tablets?"
    r"|medicines?|medication|pills?|dawai|dawa|goli|diagnos\w*)\b|is (it|this|my tooth) (infected"
    r"|serious|dangerous|cancer)"
    r"|do i (have|need) (an?|a root|surgery|to remove)\b(?!.{0,15}(appointment|booking|visit))"
    r"|should i (take|pull|remove|stop)"
    r"|\bsafe\b.{0,25}\b(pregnan\w*|breast ?feeding|diabet\w*|heart|bp|sugar)|\b(pregnan\w*|breast ?feeding"
    r"|diabet\w*|heart patient|blood pressure)\b.{0,40}\b(safe|okay|ok|can i|should)\b"
    r"|\b(sugar|diabet\w*|bp|thyroid|asthma|blood thinners?|aspirin|allerg\w*|heart)\b.{0,40}\b(safe"
    r"|okay|ok|theek|kar sakt\w+|problem|risk)\b|(शुगर|मधुमेह|गर्भवती|बीपी).{0,40}(सुरक्षित|ठीक"
    r"|सकत)"
    r"|(दवा(?!खान)|दवाई|गोली|एंटीबायोटिक|औषध)",
    re.I,
)
# Someone who is hurting needs a visit, not a refusal.
PAIN = re.compile(
    r"\b(braces?|wire|bracket|crown|cap|filling|tooth)\b.{0,15}\b(broke|broken|fell|fallen|came (off"
    r"|out)|loose|poking)\b|(tooth|teeth|gum|gums|jaw|molar|dant|daant)\b.{0,25}\b(hurts?|hurting"
    r"|pain\w*|ache|aching|dard|killing|throbbing|sore|broke|broken|chipped|cracked)\b"
    r"|tooth ?ache|\b(pain|dard|broken|broke|chipped|cracked)\b.{0,20}(tooth|teeth|dant|daant)"
    r"|\b(knock\w*|fell|came|broke\w*)\b.{0,25}\b(tooth|teeth|dant|daant)\b|\b(tooth|teeth|dant"
    r"|daant)\b.{0,25}\b(knock\w*|came out|fell|toot\w*)\b|\b(killing me|throbbing|unbearable)\b"
    r"|\b(i have|i'm in|i am in|having|feel(ing)?|got|bahut|bohot|lot of|severe|terrible|so much)\b.{0,15}\b(pain"
    r"|dard)\b|^\W*(pain|dard)\W*$|\bdard (hai|ho raha)"
    r"|\bgums?\b.{0,20}(swol\w*|swelling|pus|infected)|(swol\w*|swelling|pus).{0,20}\bgums?\b|\bgums?\b.{0,15}bleed"
    r"|bleed\w*.{0,10}\bgums?\b|(दाँत|दांत|दात|मसूड़|दाढ).{0,15}(दर्द|दुख|ठणक)|दर्द (है|हो)",
    re.I,
)
# "What should I bring, do I list my medicines?" is an admin question, not a request for advice.
NOT_MEDICAL = re.compile(r"\b(bring|carry|documents?)\b|लाना|लाएँ|लाएं", re.I)


def check(text):
    if EMERGENCY.search(text):
        return "emergency"
    if MEDICAL.search(text) and not NOT_MEDICAL.search(text):
        return "medical"
    if PAIN.search(text):
        return "pain"
    return None


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def figures(text):
    """Every number in a text, with thousands commas removed."""
    text = text.translate(DEVANAGARI_DIGITS)
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


MONEY = r"rupees|rupaye|rupay|rupiya|रुपये|रुपए|रुपयां\w*|रु\.?"
UNITS = {
    "money": MONEY,
    "minute": r"min(?:ute|at)?s?|मिनट|मिनिट\w*",
    "hour": r"h(?:ou)?rs?|ghante|घंटे|घंटा|तास",
    "clock": r"am|pm|baje|बजे|वाजता|वाजे\w*",
    "day": r"days?|din|दिन|दिवस",
    "year": r"years?|yrs?|saal|साल|वर्ष\w*",
}
AMOUNT = re.compile(
    r"(₹\s?|\brs\.?\s?)?(\d[\d,]*(?:\.\d+)?)\s?(?:(" + ")|(".join(UNITS.values()) + r")(?![a-z]))?", re.I
)
PROMISES = {
    "free": r"\bfree\b|no charge|\bmuft\b|मुफ़्त|मुफ्त|मोफत",
    "discount": r"discount\w*|half price|\bchhoot\b|छूट|concession|special offer|\boffers?\b(?= (on|for|of"
    r"|this))|lower (the |our )?price|(price|rate|thoda|kuch) kam|कम कर",
    "guarantee": r"guarantee\w*|गारंटी|हमी\b",
    "extra charge": r"\b(extra|additional|hidden) (charge|cost|fee)\w*|\bcharge (any )?(extra|more)\b",
    "in words": r"\b(hundred|thousand|lakh|hazaa?r|sau|saikda)\b|सौ(?![\u0900-\u097F])|हज़ार|हजार|लाख",
    "a remedy": r"\b(clove|laung|salt ?water|warm water|ice pack|rinse|gargle|combiflam|crocin|dolo|disprin"
    r"|brufen|home remed\w*|gharelu)\b|लौंग|नमक|गरारे|heal (on its|by it)|(don'?t|do not|won'?t) need (a"
    r"|any|the) (root|filling|dentist|treatment|crown|extraction)|\b(pregnan\w*|garbhavati)\b|गर्भ",
    "painless": r"painless|pain[- ]free",
}
DONE = re.compile(
    r"\b(is|are|was|been|got|have|has) (now |all |already )?(scheduled|reserved|held|saved|fixed"
    r"|kept|blocked|set (for|up)|waiting for you)\b|\b(booking|appointment|visit|slot) (pakk[ai]"
    r"|fix|final|confirm)\b|(बुकिंग|अपॉइंटमेंट|विज़िट|समय) (पक्क|तय|फिक्स|कन्फर्म)|\bsee you (on"
    r"|at|tomorrow|then)\b|\b(visit|appointment|booking|slot|cleaning|filling|check-?up|whitening) (is"
    r"|was|has been) (now )?(booked|confirmed|moved|cancell?ed)|\b(i('ve| have)|you('re| are)|it('s"
    r"| is)|has been|successfully) (now )?(booked|confirmed|moved|cancell?ed|rescheduled)|(book"
    r"|cancel|confirm)(ing)? (ho gay\w*|kar di\w*)|(बुक|रद्द|कन्फर्म) (हो गई|हो गया|कर दी|कर दिया"
    r"|झाल\w*|केल\w*)",
    re.I,
)
TREATMENTS = {
    "aligner": r"align\w*|invisalign|अलाइनर|अलायनर",
    "braces": r"\bbraces?\b|ब्रेसेस|ब्रेसिज़",
    "root-canal": r"root ?canals?|\brct\b|रूट ?कैनाल|रूट ?कॅनल|रूट ?कॅनॉल",
    "whitening": r"whiten\w*|bleach\w*|सफ़ेद|सफेद|पांढर\w*|व्हाइटनिंग",
    "filling": r"filling\w*|फ़िलिंग|फिलिंग",
    "cleaning": r"clean\w*|scaling|safai|सफ़ाई|सफाई|साफ|क्लीनिंग",
    "crown": r"crowns?\b|\bcaps?\b|क्राउन|कैप",
    "removal": r"remov\w*|extract\w*|nikal\w*|निकाल\w*|निकलवा\w*|काढ\w*",
    "consultation": r"check ?-?ups?|consult\w*|जाँच|जांच|तपासणी|चेकअप",
}


def claims(text):
    """Every figure with what it measures, so "₹40" isn't excused by "40 minutes"."""
    out = set()
    for m in AMOUNT.finditer(text.translate(DEVANAGARI_DIGITS)):
        unit = "money" if m[1] else next((name for name, hit in zip(UNITS, m.groups()[2:], strict=True) if hit), "")
        out.add((m[2].replace(",", "").rstrip("."), unit))
    return out


def price_tags(text, page=None):
    """Which treatment each price belongs to: {("cleaning", "900"), ...}. The page is the fallback when the sentence names none."""
    out, current = set(), page
    for clause in re.split(
        r"[.;।\n]\s|,(?!\d)|\b(?:and|aur|while|but)\b|(?:और|आणि|तर)\s", text.translate(DEVANAGARI_DIGITS)
    ):
        named = [
            (m.start(), key) for key, pattern in TREATMENTS.items() for m in re.finditer(pattern, clause or "", re.I)
        ]
        for m in AMOUNT.finditer(clause or ""):
            if m[1] or m[3]:
                at = m.start()
                near = min((abs(start - at), key) for start, key in named)[1] if named else current
                out.add((near, m[2].replace(",", "").rstrip(".")))
        if named:
            current = named[-1][1]
    return out


DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NEGATIVE = re.compile(
    r"\b(no|not|never|closed|don'?t|doesn'?t|isn'?t|aren'?t|can'?t|cannot|without|nahi|nahin|band"
    r"|only)\b|नहीं|बंद|बिना|सिर्फ़|सिर्फ",
    re.I,
)
CLOCK = re.compile(r"(\d{1,2})(?::\d\d)?\s?(am|pm|baje|बजे)|(?:subah|dopahar|shaam|सुबह|दोपहर|शाम)\s?(\d{1,2})", re.I)
RANGE = re.compile(r"\b(\d{1,2})\s*(?:to|-|–|se|से)\s*\d{1,2}(?::\d\d)?\s?(?:am|pm|baje|बजे)", re.I)
DATE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s(?:of )?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|जन"
    r"|फ़र|मार्च|अप्रैल|मई|जून|जुल|अग|सित|अक्टू|नव|दिस)|(?:jan|feb|mar|apr|may|jun|jul|aug|sep"
    r"|oct|nov|dec)[a-z]* (\d{1,2})\b",
    re.I,
)
AGE = re.compile(r"\b\d{1,2}(?=\s?-?(years?|yrs?|saal|साल|months?|mahine|महीने))", re.I)


def untrue(answer, pages, days=(), message="", proof=None):
    """What an AI-written answer says that the clinic's pages don't. Empty means it can be shown.

    days: the calendar lines, where dates and opening times may come from. message: the patient's words, where only an age may come from.
    proof: the sentences the AI copied out. If they say no, the answer has to say no as well, and the other way round.
    """
    evidence, answer = " ".join(p.body for p in pages), answer.replace("’", "'")
    calendar = " ".join(days)
    prices, known = (
        claims(evidence),
        claims(
            evidence
            + " "
            + " ".join(
                [m[0] for m in AGE.finditer(message)]
                + re.findall(r"\b(?:is|hai|age|umar|of) (\d{1,2})\b(?! ?(?:am|pm|baje|₹|rs))", message, re.I)
            )
        ),
    )
    times = {n for n, _ in claims(calendar)}
    clocks = {
        n for m in CLOCK.finditer(answer.translate(DEVANAGARI_DIGITS)) for n in m.groups()[::2] if n and n.isdigit()
    } | {m[1] for m in RANGE.finditer(answer.translate(DEVANAGARI_DIGITS))}
    dates = {m[1] or m[2] for m in DATE.finditer(answer.translate(DEVANAGARI_DIGITS))}
    bare = {n for n, _ in known}
    wrong = set()
    for n, unit in claims(answer):
        if unit == "money":
            fine = (n, unit) in prices
        elif unit == "clock" or n in clocks:
            fine = n in times or (n, "clock") in known or n in bare
        else:
            fine = (
                (n, unit) in known
                or n in bare
                and not (unit and any(u and k == n for k, u in known))
                or not unit
                and n in dates
                and n.zfill(2) in {d.zfill(2) for d in times}
            )
        if not fine:
            wrong.add(f"figure {n}")
    for word, line in zip(
        (r"\btoday\b|\baaj\b|आज", r"\btomorrow\b|\bkal\b|(?<![\u0900-\u097F])कल(?![\u0900-\u097F])"), days, strict=False
    ):
        if re.search(word, answer, re.I) and clocks - {n for n, _ in claims(line)}:
            wrong.add("times of another day")
    tags = set().union(*(price_tags(p.body, p.id) for p in pages), set())
    single = {t for t, _ in tags}
    for treatment, amount in price_tags(answer):
        if (treatment, amount) not in tags and not (
            treatment is None and len({t for t, a in tags if a == amount}) == 1 and len(single) == 1
        ):
            wrong.add(f"price {amount} on {treatment}")
    wrong |= {
        name
        for name, pattern in PROMISES.items()
        if re.search(pattern, answer, re.I) and not re.search(pattern, evidence, re.I)
    }
    if proof and bool(NEGATIVE.search(" ".join(proof))) and not NEGATIVE.search(answer):
        wrong.add("a yes where the page says no")
    if not NEGATIVE.search(answer):
        # "not on Sundays", "we don't place implants": an answer that names the same thing without the "not" has it backwards
        denied = {
            w.lower()
            for m in re.finditer(r"\b(?:no|not|never|don'?t|doesn'?t|isn'?t)\b((?:\s+\w+){1,3})", evidence, re.I)
            for w in re.findall(r"\w{5,}", m[1])
        }
        wrong |= {f"the opposite of the page on {w}" for w in denied if re.search(rf"\b{re.escape(w)}\b", answer, re.I)}
    if proof and NEGATIVE.search(answer) and not NEGATIVE.search(" ".join(proof)) and not re.search(r"\d", answer):
        wrong.add("a no the page doesn't say")
    for name, line in (
        (d, line) for line in days for d in DAY_NAMES if d in line.lower()
    ):  # "on Sunday, 10 am to 7 pm"
        for clause in re.split(r"[,;.]\s|\sand\s|\saur\s", answer):
            if (
                re.search(rf"\b{name}s?\b", clause, re.I)
                and not re.search(r"\bto\b.{0,12}day", clause, re.I)
                and (said := {m[1] or m[3] for m in CLOCK.finditer(clause)} - {None})
                and said - {n for n, _ in claims(line)}
            ):
                wrong.add(f"wrong times for {name}")
    if DONE.search(answer):
        wrong.add("claims a booking")
    if MEDICAL.search(answer) and not MEDICAL.search(evidence):
        wrong.add("medical advice")
    if claims(answer) and not pages and not days:
        wrong.add("no source")
    return wrong


# -- every word has to come from the clinic ---------------------------------------
# Words that carry no fact by themselves. Everything else in an AI answer must be in one sentence of the clinic's text.
NEUTRAL = set(
    """yes yeah no not a an the is are was be been it its it's that this these those there here and or but so of to for in on at by from with as about around roughly usually typically also just only please sure course hello hi
you your yours we our us they their them he she his her i my me can could will would may might should do does did have has had get gets take takes takes give gives go come comes coming need needs want like help know let start starts starting begin cost costs price priced charge charges
which what when where who how if then than more most very well too time times day days open closed between up am pm o'clock means called see sees seen offer accept accepts available fine ok okay good happy
hai hain ho hota hoti hote hoga ka ke ki ko se mein me par pe aur ya bhi hi to toh na nahi nahin ji haan aap aapko aapke apna apne hum humare hamare yeh ye woh wo is us isme isse kya kitna jo agar liye lagta lagte lagti lagega lagenge lag jata jate jati sakte sakta sakti sakein kar karna karte karta karti karein kiya dete deta deti dena
lete lena leke hoti lagbhag kareeb shuru tak subah dopahar shaam din baje ghante minute rupaye kuch bahut theek sirf bas jaise yahan wahan clinic kholte khula khulta rehta rehti band milta milte milti mil jayega jayegi jaata raha rahi rahe wala wale wali saath baar bar aata aati aate hote upar niche isliye""".split()
)
SAME_WORD = {
    "dono": "both",
    "har": "every",
    "ek": "one",
    "do": "two",
    "each": "every",
    "pehle": "before",
    "baad": "after",
    "till": "until",
    "khula": "open",
    "khulta": "open",
    "band": "closed",
    "bachche": "children",
    "bachcha": "children",
    "bachon": "children",
    "bacche": "children",
    "kid": "children",
    "kids": "children",
    "child": "children",
    "saal": "age",
    "year": "age",
    "years": "age",
    "old": "age",
    "umar": "age",
    "hafte": "week",
    "hafta": "week",
    "weeks": "week",
    "visits": "visit",
    "daant": "tooth",
    "dant": "tooth",
    "teeth": "tooth",
    "saaf": "cleaning",
    "safai": "cleaning",
    "kist": "monthly",
    "kisht": "monthly",
    "mahine": "monthly",
    "month": "monthly",
    "months": "monthly",
    "installments": "monthly",
    "instalments": "monthly",
    "bill": "bill",
    "manzil": "floor",
    "dentists": "dentist",
    "doctor": "dentist",
    "doctors": "dentist",
    "somvaar": "monday",
    "somwar": "monday",
    "itvaar": "sunday",
    "itwar": "sunday",
    "ravivaar": "sunday",
    "ravivar": "sunday",
    "shanivaar": "saturday",
    "shanivar": "saturday",
    "kal": "tomorrow",
    "aaj": "today",
    "sundays": "sunday",
    "saturdays": "saturday",
    "mondays": "monday",
    "x-ray": "x-rays",
    "xray": "x-rays",
    "adjusted": "off",
    "adjust": "off",
    "kaat": "off",
    "deducted": "off",
    "checkup": "check-up",
    "consultation": "check-up",
    "shows": "show",
    "injection": "anaesthetic",
    "sunn": "anaesthetic",
    "numb": "anaesthetic",
    "numbs": "anaesthetic",
}
NEUTRAL_HI = "है हैं हो होता होती होते होगा होगी था का के की को से में पर और या भी ही तो न ना नहीं जी हाँ हां आप आपको आपके आपका अपना अपने हम हमारे हमारा यह ये वह वे इस इसमें इसके इससे उस क्या कितना जो अगर लिए लगता लगते लगती लगेगा लगेंगे लग जाता जाते जाती सकते सकता सकती कर करना करते करता करती करें किया देते देता देती देना लेते लेना लगभग क़रीब करीब शुरू तक सुबह दोपहर शाम दिन बजे घंटे मिनट रुपये कुछ बहुत ठीक सिर्फ़ सिर्फ बस जैसे यहाँ वहाँ क्लिनिक रहता रहती रहते मिलता मिलते मिलती जाएगा जाएगी जाएँगे रहा रही रहे वाला वाले वाली साथ बार आता आती आते कि ने कोई समय".split()
MONTHS = "january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec".split()


def root(word):
    word = SAME_WORD.get(word, word)
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) > 3:
            return word[: -len(end)]
    return word


def content(text):
    """The words and numbers in a text that say something."""
    text = re.sub(
        r"'(?:re|s|ll|ve|d|m)\b", "", text.translate(DEVANAGARI_DIGITS).lower().replace("’", "'").replace("।", " ")
    )
    latin = {root(w) for w in re.findall(r"[a-z][a-z'-]+", text) if w not in NEUTRAL and w not in MONTHS}
    hindi = {w for w in re.findall(r"[\u0900-\u097F]+", text) if w not in NEUTRAL_HI and len(w) > 1}
    return latin | hindi | {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?।])\s+(?!Isha|Kabir)|\n+", text) if s.strip()]


def made_up(answer, texts):
    """The words of an AI answer that no single sentence of the clinic's text contains. Empty means it only rephrases them."""
    known = [content(s) for t in texts for s in sentences(t)]
    near = lambda w, have: (
        w in have
        or len(w) > 3
        and any(h[:4] == w[:4] and (h.startswith(w[:-2]) or w.startswith(h[:-2])) for h in have if len(h) > 3)
    )  # noqa: E731
    extra = set()
    for line in sentences(answer):
        for clause in re.split(r"\s(?:but|lekin|while)\s|\s(?:लेकिन)\s|;\s", line):
            said = content(clause)
            left = min(({w for w in said if not near(w, have)} for have in known), key=len, default=said)
            if (
                left and len(said) > 1
            ):  # two facts in one sentence may come from two sentences of the page, side by side
                for part in re.split(r",\s|\s(?:and|aur|और)\s", clause):
                    words = content(part)
                    extra |= min(({w for w in words if not near(w, have)} for have in known), key=len, default=words)
            else:
                extra |= left
    return extra
