"""What people type, as patterns: the rules use them, and they catch what the AI must not decide."""

import re

import booking

# What people type before they ask a real question.
ABOUT = re.compile(
    r"\b(who|what) are you\b|\b(is this|are you) (a |an )?(real|human|person|bot|robot|ai|machine)"
    r"|what can you do|how (do|does) (you|this) work"
    r"|^\W*(can you )?(please )?help( me)?\W*$|(आप|तुम) कौन|क्या कर सकते|मदद",
    re.I,
)
HUMAN = re.compile(
    r"(talk|speak|chat|connect).{0,15}\b(human|person|someone|somebody|staff|team|agent|receptionist)"
    r"|real person|\bcall me\b|call ?back|baat kar(ni|na|wa)|किसी से बात|बात करनी|कॉल करें",
    re.I,
)
HELLO = re.compile(
    r"^\W*(hi+|hello+|helo|hey+|namaste|namaskar|good (morning|afternoon|evening)|नमस्ते|नमस्कार"
    r"|हेलो)( (there|sir|madam|mam|maam|doctor|team|ji|bhaiya))?\W*$",
    re.I,
)
THANKS = re.compile(
    r"^\W*(ok(ay)?,? )?(thanks?|thank ?you|ty|great|perfect|cool|nice|ok(ay)?|got it|shukriya|dhanyavaad"
    r"|धन्यवाद|शुक्रिया|ठीक है)\b.{0,20}$|^\W*(धन्यवाद|शुक्रिया|ठीक है)",
    re.I,
)
BYE = re.compile(r"^\W*(bye|good ?bye|good ?night|see you|alvida|अलविदा)\b.{0,15}$|^\W*अलविदा", re.I)

PERSONAL = re.compile(r"\b(my|mine|mera|meri|mere)\b|मेर[ाीे]|माझ", re.I)
UPSET = re.compile(
    r"\b(ridiculous|useless|pathetic|worst|rude|horrible|terrible (service|experience|clinic)|complain\w*"
    r"|complaint|refund my|waited? (for )?\d+|(nobody|no ?one) (even |ever |was |is )?(there|here"
    r"|said|calls?|called|picks?|answers?|answered|repl\w+|told|bothered)|awful|wapas karo|(want"
    r"|need|give).{0,12}(refund|money back)|cheated|bakwas|bekar|legal|lawyer|sue)\b|शिकायत|बकवास"
    r"|बेकार|तक्रार",
    re.I,
)
ASK_THEM = re.compile(
    r"^\W*((yes|yep|ok|okay|please|haan|sure),? ?)*(ask|check with)\b( (the |your )?(team|them"
    r"|clinic|doctor|staff)|\W*$)|टीम से पूछ|\bp[ou]+ch(o|na|h? ?lo| ?kar)",
    re.I,
)

# What the question is about, once the topic itself is set aside.
PRICE = re.compile(
    r"\b(how much|price\w*|costs?|charges?|fees?|rates?|expensive|kitn[aei]\w*|kharch\w*|paisa"
    r"|paise|lagega|lagta)\b|(कितन|खर्च|कीमत|क़ीमत|दाम|किती|रेट)[\u0900-\u097F]*",
    re.I,
)
DURATION = re.compile(
    r"\b(how long|how many (minutes|hours|visits|sittings|days)|duration|kitn[ai] (time|der|samay))\b"
    r"|कितना (समय|टाइम)|कितनी देर|किती वेळ",
    re.I,
)
TIMED = re.compile(r"minute|hour|visits?\b|मिनट|घंट|बार")
OPENING = re.compile(r"चालू|सुरू|सुरु|\b(open|opened|closed?|closing|working|work|khul\w*|band)\b|खुल|बंद|उघड", re.I)
REQUEST = re.compile(
    r"^\W*(ok(ay)?|and|so|aur|acha)?\W*(can|could|may|shall|will) (i|we|he|she|they|you|dr\.?)\b[^?]*\??\W*$"
    r"|\b(aa jau\w*|aa sakt\w+)\b[^?]*\??\W*$",
    re.I,
)
QUESTION = re.compile(
    r"\?|\b(how|what|which|who|where|when|why|is|are|do|does|can|could|will|kya|kitn\w+|kahan|kab"
    r"|kaun\w*|hai kya)\b|क्या|कितन|कहाँ|कहां|कब|कौन|कैसे|किती|का\b",
    re.I,
)
SPLIT = re.compile(r"[?।\n;,]+|\b(?:and|also|aur|plus)\b|(?<!\S)(?:और|आणि|तसेच)(?!\S)", re.I)

# What they want to do about a visit.
BOOK = re.compile(r"\b(book(ing)?|appointment|slot|schedule|reserve)\b|अपॉइंटमेंट|अपॉइन्टमेंट|बुक|बुकिंग", re.I)
ABOUT_BOOKING = re.compile(
    r"\b(fees?|free|refund|policy|without|necessary|required|need an|how (do|can|to)|show|list"
    r"|all)\b.*\b(book\w*|appointments?|cancel\w*)|\b(cancell?ation|cancel|reschedule|miss(ed)?)\b"
    r"|कैंसिल|रद्द|बिना",
    re.I,
)
COMING = re.compile(
    r"\b(want|need|like|can|could|may|shall|will|would|planning|going) .{0,12}\b(come|visit|drop in"
    r"|see (the|a) (dentist|doctor|dr))\b|\b(aana|aane|aa sakt\w+|aaun\w*|dikhana)\b|\b(coming"
    r"|come) (in|over|now|today|tomorrow)\b|आना (है|चाह)|आ सकत|आऊँ|आऊं|दिखा सक|दिखाना है|दिखाने"
    r"|करवा(ना|ने) (है|हैं)|karwana hai|karvana hai|\b(aa|le ?ke aa|la) (jau\w*|jaun|sakt\w+)\b"
    r"|ला सक|ले आ|यायचं|यायचे|येऊ",
    re.I,
)
KNOCKED = re.compile(
    r"\b(knock\w* out|fell out|came out|(daant|dant) (?!.{0,30}(nikalwa|nikaalna|nikalna)).{0,12}(nikal"
    r"|gir|toot)\w*.{0,14}(haath|haat|hath|gaya|gayi|gya|aa gaya)|tooth (is |has )?(out|shaking"
    r"|loose|broken|broke|chipped)|dant toot\w*|daant toot\w*|toot gaya)\b|दाँत (टूट|निकल|हिल)",
    re.I,
)
FREE = re.compile(r"\b(free|available|availability|possible|khaa?li)\b|खाली", re.I)
INSTEAD = re.compile(
    r"\b(instead|rather|make it|can (we|i|you) (do|make)|ki jagah|ke badle|(kar|ho) (sakt\w+|payeg\w+"
    r"|jayeg\w+))\b|की जगह|के बजाय",
    re.I,
)
SEE = re.compile(r"\bsee (the|a|an)? ?(dentist|doctor|dr)\b|डॉक्टर को दिखा|dikhana (hai|tha)", re.I)
FOR = {
    "consultation": "checkup",
    "children": "checkup",
    "root-canal": "checkup",
    "braces": "checkup",
    "cleaning": "cleaning",
    "filling": "filling",
    "whitening": "whitening",
}
HOLD = re.compile(
    r"\b(let me|i'?ll|will) (ask|check|think|see|confirm|talk)\b|\b(hold on|one (min\w*|sec\w*)"
    r"|give me a (min\w*|sec\w*)|get back|baad me|soch\w*|puch kar|pooch ke)\b|बाद में|सोच|पूछकर",
    re.I,
)
LEFTOVER = re.compile(
    r"\b(kal|aaj|parso|ko|ok|okay|yes|theek|thik|hai|chalega|then|tomorrow|today|morning|evening"
    r"|afternoon|day after|next|this|mean|i mean|actually|baje|no|for|me)\b|[0-9]+(st|nd|rd|th"
    r"|am|pm)\b|\b("
    + "|".join(m.lower() for m in booking.MONTHS["en"])
    + r")[a-z]*\b|बजे|ठीक|कल|आज|परसों|चलेगा|"
    + "|".join(booking.WEEKDAYS),
    re.I,
)
CANCEL = re.compile(
    r"^\W*((actually|ok|no|sorry|pls|please|just|can you),? )*cancel( pls| please| kar do| karo)?\W*$"
    r"|\b(cancel|delete)\b.{0,20}\b(my|the|it|this|visit|appointment|booking)\b(?!.*\b(fees?|charge"
    r"|free|how|policy)\b)|\b(can't|cannot|cant|won't) (come|make it)\b|(अपॉइंटमेंट|बुकिंग|विज़िट).{0,12}(रद्द"
    r"|कैंसिल|कैंसल|कैन्सल) (कर दो|कर दें|कर दीजिए|करनी है|करना है|करो)",
    re.I,
)
MOVE = re.compile(
    r"\b(reschedule|postpone|prepone|move|shift|change)\b.{0,25}\b(appointment|booking|visit|it"
    r"|timing|time|to)\b(?!.*\b(fees?|charge|free|how|policy)\b)|(अपॉइंटमेंट|बुकिंग|विज़िट|समय).{0,12}(बदल"
    r"|आगे)",
    re.I,
)
ANOTHER = re.compile(
    r"\b(another|one more|also|now|next|and)\b.{0,20}\b(visit|appointment|booking|slot|wife|husband"
    r"|son|daughter|mother|father|mom|mum|dad|brother|sister|friend|one)\b|\bke liye bhi\b|\b(mummy"
    r"|papa|mumm?y|wife|husband|bhai|behen|beta|beti)\b.{0,20}\bbhi\b|के लिए भी",
    re.I,
)
MINE = re.compile(
    r"\b(already|have) booked\b|\b(is|has|was) (it|my \w+)( been)?( \w+)? (cancell?ed|booked|confirmed"
    r"|moved)\b|\b(when|what time|which day|what day|check|confirm\w*|remind)\b.{0,20}\bmy (appointment"
    r"|booking|visit)|\bmy (appointment|booking|visit)\b.{0,20}\b(when|time|confirmed|booked|status"
    r"|details)\b|\b(mera|meri) (appointment|booking).{0,10}\bkab\b|(मेरा|मेरी) (अपॉइंटमेंट|बुकिंग"
    r"|विज़िट).{0,10}कब",
    re.I,
)


def chip(label, action=None):
    return {"label": label, "send": action or label}


WRONG_NAME = re.compile(
    r"\b(naam|name|spelling|spelt|spelled)\b.*\b(galat|wrong|incorrect|not|sahi|correct|change"
    r"|badal\w*|theek|mistake|fix|is|hai)\b|\b(wrong|incorrect|galat|correct|change|fix)\b.*\b(naam"
    r"|name|spelling)\b|नाम.*(गलत|ग़लत|सही|बदल|ठीक)|(गलत|ग़लत|सही).*नाम",
    re.I | re.S,
)
# A whole tooth that has come out, which can't wait. A chipped or loose one gets the soonest check-up.
TOOTH_OUT = re.compile(
    r"\bknock\w* out\b|\b(tooth|teeth)\b.{0,25}\b(fell|came|is|has come) out\b|\btooth\b.{0,20}\bin (my"
    r"|his|her) hand|\b(daant|dant)\b.{0,25}\b(nikal|gir)\w* (gaya|gayi|gya|ke|kar)\b|दाँत.{0,20}(निकल"
    r"|गिर) (गया|गई|कर|के)|दांत.{0,20}(निकल|गिर) (गया|गई|कर|के)",
    re.I,
)
MILK_TOOTH = re.compile(r"\b(milk|baby) (tooth|teeth)\b|doodh ke daa?nt|दूध के दाँत|\b(filling|crown|cap)\b", re.I)
HAGGLE = re.compile(
    r"\bdiscounts?\b|\bconcession\b|\b(thoda |kuch )?(kam|less) (kar|karo|kr|kijiye|karwa|hoga"
    r"|ho|me|mein)\w*|\b(best|last|final|lowest) (price|rate)\b|\b\d{3,6} ?(₹|rs|rupees?|rupaye)? ?(me"
    r"|mein) (ho|kar|kr|de|dog|karog)\w*|\bcan you (do|make) (it )?(for )?(₹|rs\.?)? ?\d{3,6}\b"
    r"|\bnegotia\w*|डिस्काउंट|छूट|कम (कर|हो)\w*",
    re.I,
)
HALF = re.compile(r"\b\d{1,2}[:.](?!00)[0-5]\d\b|\bsaa?dhe\b|\bhalf past\b|साढ़े|साढे", re.I)
YOUNG = re.compile(
    r"(?<!for )(?<!last )(?<!since )(?<!past )\b(?:0|1|2)(?:\.\d)? ?(?:yrs?|years?|saal|sal|साल)\b(?! ?(?:ago|back|earlier|pehle|pahle|se\b|warranty|guarantee|पहले|से))"
    r"|\b(?:[1-9]|[12]\d|3[0-5]) ?(?:months?|mahin\w*|महीन\w*)[ -]?(?:old|ka|ki|का|की)\b"
    r"|\b(?:dhai|dedh|do|ek) (?:saal|sal)\b(?! ?(?:pehle|pahle|se\b))|(?:ढाई|डेढ़|दो|एक) साल(?! ?(?:पहले|से))",
    re.I,
)
CHILD = re.compile(
    r"\b(child|kid|baby|toddler|son|daughter|boy|girl|beti|beta|bet[ei]|bachch\w*|bacch\w*|he|she|him|her|old)\b"
    r"|बेटी|बेटा|बेटे|बच्च",
    re.I,
)
TONGUE = re.compile(  # a message that only asks for another language
    r"\W*(?:(?:please|pls|can you|could you|can u|bhai|kindly|ok|sorry) )*(?:(?:tell|speak|talk|reply|say|write|answer|explain|chat|type|continue|switch|change)(?: (?:me|it|this|that|to me|again|please|pls|the language))* )?(?:(?:in|to) )?"
    r"(?P<en>english)(?: (?:please|pls|me|mein|main|m|bolo|batao|bataiye|boliye|baat karo|karo|only))*\W*"
    r"|\W*(?:(?:please|pls|can you|could you|can u|kindly) )*(?:tell|speak|talk|reply|say|write|answer|explain|chat|type|continue|switch|change)(?: (?:me|it|this|that|to me|again|the language))*(?: (?:in|to))? (?P<hi>hindi)(?: (?:please|pls|only))*\W*"
    r"|\W*(?:please |pls |bhai )?(?P<hl>hinglish|hindi)(?: (?:me|mein|main|m|please|pls|bolo|batao|bataiye|boliye|baat karo|karo))*\W*"
    r"|\W*(?:कृपया )?(?:(?P<hi2>हिंदी|हिन्दी)|(?P<en2>अंग्रेज़ी|अंग्रेजी|इंग्लिश))(?: (?:में|मे|बताइए|बताओ|बोलिए|बोलो|बात करें|बात करो))*\W*",
    re.I,
)
HURTS = re.compile(r"\b(dard|pain\w*|hurt\w*|\w*ache|aching|sore|swollen|swelling|sujan|soojan)\b|दर्द|सूजन", re.I)
KEEP = re.compile(  # after "Shall I cancel this visit?"
    r"\W*(?:(?:no|nahi|nahin|wait|sorry|actually|oh|ok|please|pls|नहीं|रुको)\W+)*"
    r"(?:keep (?:it|the visit|my visit|the appointment|my appointment|that)|don'?t cancel(?: it)?|leave it(?: as it is)?|rehne do|rehne dijiye|mat (?:karo|kar|kijiye|cancel karo)|cancel mat (?:karo|kijiye|karna)|रहने दो|रहने दीजिए|कैंसल मत करो|मत करो)(?: (?:please|pls|na|yaar|then))?\W*",
    re.I,
)
WHY_NUMBER = re.compile(
    r"\b(why|what for|kyu\w*|kyo\w*|kis ?liye)\b.{0,40}\b(number|phone|mobile|contact)\b|\b(number|phone|mobile)\b.{0,25}\b(kyu\w*|kyo\w*|kis ?liye|what for)\b|नंबर.{0,20}(क्यों|किसलिए)|(क्यों|किसलिए).{0,20}नंबर",
    re.I,
)
ASK_TEAM = re.compile(
    r"\b(ask|check with|tell) (the |your |my )?(team|clinic|reception\w*|staff|doctor|dentist|them)\b"
    r"|\b(team|clinic|reception|doctor) (se|ko) (puch|pooch|bol|bata)\w*|(टीम|क्लिनिक|रिसेप्शन|डॉक्टर) (से|को) (पूछ|बता|बोल)",
    re.I,
)
