"""Finds the section of the clinic's documents that answers a question.

The ranking is BM25. The important part is `coverage`: how much of what the
person actually asked about appears in the section we found. A question about
parking matches nothing in the documents, so coverage is near zero and the
assistant says it doesn't know instead of guessing.
"""

import difflib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import booking

HEADING = re.compile(r"^##\s+(?P<title>.+?)\s*\{#(?P<id>[\w-]+)\}\s*$")
ALIASES = "also asked as:"
WORD = re.compile(r"[a-z0-9]+|[\u0900-\u097F]+")

STOP = set(
    """
a an the is are was be been am do does did can could will would should may might i me my mine we our us you your
it its this that these those to of in on at for from with by and or if so as any some have has had get got there
here them him her everyone what which how when please tell know want need like just about much many hi hello hey thanks thank ok okay
cost costs price prices charge charges rate rupees rs inr s t m re ll ve d not no yes also one per more
year years old age month months
come go use reuse work treat remove removing reach accept possible after before into offer provide give available treatment treatments clinic teeth tooth dental take takes long let make done someone
hai hain ka ki ke ko kya kitna kitne kitni mein main me aap mujhe hota hoti se par aur kar karte karna karwana
mera mere meri dikhana dikhani dikhaana hamara hamare apna apne lagega lagta chahiye batao bataiye ho raha rahi hu hoon bhi chalega chalta milega milta dekhte dekhta aata aate wala wale iska liye ye yeh woh
है हैं का की के को क्या कितना कितने कितनी में मैं मुझे आप आपके से पर और कर करते करना करवाना होता होती लगता लगेगा लगेंगे
चाहिए बताइए बताओ हो रहा रही हूँ हूं भी यह वह कैसे खर्च कीमत दाम दाँत दाँतों दांत दांतों मेरा मेरी मेरे अपना अपने क्लिनिक तक साथ लिए या आता आते आना देखते मिलता मिलेगा सकता सकते सकती वाला आपका आपकी चलता चलती चलेगा वहाँ वहां यहाँ यहां
bhaiya bhai didi sir madam mam maam bro doc hes shes hi's actually btw wait first really still long kitni der lag lagta mch cud u ur need want come aana jana kare karein karna
charging charged total approx approximately roughly around cheap cheapest best good nice sure
sab sabka all everything list whole diff difference between wise vs versus compare compared apka aapka aapke paas bhejo bhej send share sanga sang na la cha chi che ahe aahe
yeil lagtil lagel tak anything something nothing hota namaskar kase pls sir's appointment book booking
पैसे लागतील लगेंगे लागेल सांगा सांग uske uski unka kab same log aau aaun बघता पाहता किती येतो येते असते असतो आहे आहेत का करायला मला पाहिजे तुम्ही तुमचे माझे माझा माझी आणि साठी कसे काय दात देर
""".split()
)


def stem(word):
    if re.match(r"[a-z]", word):
        for ending in ("ings", "ing", "ies", "es", "ed", "s"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                return word[: -len(ending)] + ("y" if ending == "ies" else "")
        if word.endswith("e") and len(word) > 4:
            return word[:-1]
    return word


def tokens(text):
    # Drop the Devanagari nukta so common spelling variants match each other.
    text = text.lower().replace("\u093c", "").replace("-", " ")
    for joined, plain in (("\u095e", "फ"), ("\u095b", "ज"), ("\u095c", "ड"), ("\u095d", "ढ")):
        text = text.replace(joined, plain)
    words = WORD.findall(text)
    return [stem(SAME.get(w, w)) for w in words if w not in STOP_PLAIN and not w.isdigit()]


MOST_WORDS = 25  # nobody asks about more than this at once, and each unknown word costs a spelling check
STOP_PLAIN = {w.replace("\u093c", "") for w in STOP}
# "Fee" matters in "consultation fee?" but not in "cancellation fee?". Use these only when nothing else is left.
VAGUE = {
    stem(w) for w in "fee fees paid pay kharcha kharch paisa फीस kahan kahaan kidhar where कहाँ कहां open".split()
} | {"कहा"}
# Different words, same thing.
SAME = {
    "car": "park",
    "gaadi": "park",
    "gadi": "park",
    "vehicle": "park",
    "bike": "park",
    "scooter": "park",
    "गाड़ी": "पार्किंग",
    "गाडी": "पार्किंग",
    "kids": "child",
    "wheel": "wheelchair",
    "timings": "timing",
    "invisalign": "aligner",
    "invisible": "aligner",
    "patta": "address",
    "बाजार": "पता",
    "ravivaar": "ravivar",
    "itvaar": "sunday",
    "itwaar": "sunday",
}


@dataclass
class Section:
    id: str
    title: str
    body: str
    aliases: str = ""
    source: str = ""
    terms: Counter = field(default_factory=Counter)

    def index(self):
        # Titles and aliases say what a section is about, so they count for more.
        self.terms = Counter(tokens(self.body))
        for word in tokens(self.title) + tokens(self.aliases):
            self.terms[word] += 3
        return self


@dataclass
class Match:
    section: Section
    score: float
    coverage: float


def load(folder):
    sections = []
    for path in sorted(Path(folder).glob("*.md")):
        current = None
        for line in path.read_text(encoding="utf-8").replace("{phone}", booking.PHONE_SHOWN).splitlines():
            heading = HEADING.match(line)
            if heading:
                current = Section(heading["id"], heading["title"], "", source=path.name)
                sections.append(current)
            elif current and line.lower().startswith(ALIASES):
                current.aliases = line[len(ALIASES) :].strip()
            elif current and line.strip():
                current.body = f"{current.body} {line.strip()}".strip()
    return sections


class Knowledge:
    def __init__(self, sections):
        self.sections = [s.index() for s in sections]
        self.df = Counter(w for s in self.sections for w in s.terms)
        self.avg = sum(sum(s.terms.values()) for s in self.sections) / max(1, len(self.sections))

    def idf(self, word):
        n = len(self.sections)
        return math.log(1 + (n - self.df[word] + 0.5) / (self.df[word] + 0.5))

    def correct(self, word):
        """Fix small typos, but only against words the documents contain."""
        if word in self.df or len(word) < 5:
            return word
        close = difflib.get_close_matches(word, self.df, n=1, cutoff=0.8)
        return close[0] if close else word

    def search(self, question, limit=4):
        words = list(dict.fromkeys(tokens(question)))[:MOST_WORDS]
        query = [self.correct(w) for w in words if w not in VAGUE] or words
        if not query:
            return []
        wanted = sum(self.idf(w) for w in query)
        found = []
        for section in self.sections:
            size = sum(section.terms.values())
            score = covered = 0.0
            for word in query:
                tf = section.terms[word]
                if tf:
                    covered += self.idf(word)
                    score += self.idf(word) * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * size / self.avg))
            if score:
                found.append(Match(section, score, covered / wanted))
        return sorted(found, key=lambda m: -m.score)[:limit]
