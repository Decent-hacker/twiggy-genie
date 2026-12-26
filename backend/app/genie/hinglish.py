"""Rewrite Roman-Hindi (Hinglish) food ordering into the English the Genie parses.

``normalize`` is pure: no I/O, no model calls. It runs *after* the raw yes/no
check in ``Agent.turn`` and *before* ``parse``. It only ever produces strings the
deterministic ``control``/``parse`` paths in ``intent.py`` understand.

Safety rules:
* Text with no Hinglish marker word is returned untouched (normal English).
* It never emits a confirmation (yes/haan/confirm) or a cancellation, and never
  drops a negation. A negation is either rewritten into an explicit English
  restriction (``moongfali nahi`` -> ``no peanut``) or the whole message becomes
  ``CLARIFY``, which ``control`` turns into a harmless "which dish?" question.
"""

import re

CLARIFY = "something nice"


def _vocabulary(words: str) -> frozenset[str]:
    return frozenset(words.split())


_NUMBERS = {
    "ek": 1, "one": 1, "do": 2, "two": 2, "teen": 3, "three": 3,
    "char": 4, "chaar": 4, "four": 4, "paanch": 5, "panch": 5, "five": 5,
    "chhe": 6, "chhah": 6, "che": 6, "six": 6, "saat": 7, "seven": 7,
    "aath": 8, "eight": 8, "nau": 9, "nine": 9, "das": 10, "ten": 10,
}  # fmt: skip
_NUM = r"(?:\d+|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_NEG = {"nahi", "nahin", "nhi", "nhin", "mat"}
_NEG_RE = r"(?:nahi|nahin|nhi|nhin|mat)"
_TAIL = r"(?:\s+(?:chahiye|chahie|chaiye|chalega|dalna|daalna|dalo|daalo|dena|hona chahiye|hona|ho|wala|wale|wali))*"

# Any of these tokens means the text is Hinglish and worth rewriting.
_MARKERS = _vocabulary("""nahi nahin nhi nhin mat karo kar kardo karna kijiye kariye dijiye ke ki ka ko
    andar ander tak mein mai se kam hai hain chahiye chahie chaiye dikhao dikha dikhaiye
    batao bata bataiye kuch mujhe mujhko aur rupaye rupay rupiya rupiye ghante ghanta
    ghanti teekha teekhi teekhe halka halki jyada zyada thoda sirf bina wala wali wale
    kahan kaha kahaan kidhar kab hata hatao hato nikal nikalo nikaal nikaalo jagah badal
    badlo badle khali mera meri mere apna isko usko ise wahi roz dena dedo daal daalo
    dalo jodo jod mangao mangwao manga mangwa lao laao bhej bhejo rehne chhod chhodo
    chodo ruko rukiye radd raddh moongfali moongphali mungfali mungphali kaju badam
    akhrot doodh dahi anda ande jhinga jheenga gehu gehun pyaz pyaaz lehsun bhook bhukh
    lagi lagega lagegi aayega aayegi pehla pehli doosra doosri dusra dusri teesra teesri
    tisra tisri badhao badhado shakahari aadha aadhe dedh ek teen paanch panch chhe saat aath nau das haan han
    haanji theek thik accha achha dekho dekh dekhna jaldi abhi baad karna bajet khana
    nashta logon logo""")
_STOP = {"cancel", "radd", "raddh", "stop", "ruko", "rukiye", "ruk", "rehne", "chhod",
         "chhodo", "chod", "chodo", "band", "bandh"}  # fmt: skip
_AFFIRM = _vocabulary("""haan han haa haanji ji theek thik hai ok okay accha achha sahi kar karo kardo do
    dijiye kijiye kariye done pakka bilkul zaroor yes yep yup sure please plz pls bhai
    yaar ho gaya chalega chalo aage proceed lo le lijiye de dedo""")
# After a preview these are close to a yes. They bring the preview back, never an order.
_GO_AHEAD = _AFFIRM | _vocabulary("yeah yea confirm place order it the my go ahead")
_FILLER = _vocabulary("""please plz pls zara jara ji bhai bhaiya yaar mujhe mujhko mera meri mere apna haan
    han haa haanji yes yep yup accha achha theek thik ko ki ka ke se mein hai hain hi
    toh bas sirf pure hoon hu""")
_WORDS = {"kuch": "something", "aur": "and", "khana": "food", "bajet": "budget"}

_ARRIVE = {"lagega", "lagegi", "aayega", "aayegi", "pahunchega", "pahunchegi"}
_CART_OK = _vocabulary("""cart view mera meri mere apna mein me kya hai hain dikhao dikha dikhaiye dikhana
    dekho dekhna dekh batao bata bataiye show karo kar do ek baar abhi ka ki ko ke items
    list please plz zara jara ji""")
_TRACK_OK = _vocabulary("""mera meri mere apna order khana delivery parcel track status ka ki ko ke kahan kaha
    kahaan kidhar hai hain kab tak aayega aayegi pahunchega pahunchegi pahuncha pahunchi
    pahunch kitni kitna der time lagega lagegi abhi ab karo kar do dikhao batao bata ek
    baar please plz ji zara ho hoga hogi gaya gayi""")
_PREVIEW_OK = _vocabulary("""order place checkout check out preview bill total final mera meri ka ki ko ke ab
    abhi karo kar do kardo kijiye kariye dijiye dikhao dikha batao bata show ek baar
    please plz ji kitna kitni hua hai hoga summary dekho dekhna zara jara""")
_USUAL_OK = _vocabulary("""mera meri mere apna usual wala wali wahi roz ka ki ko order add karo kar do dikhao
    batao bata favourite favorite hamesha jo dena de ek baar please plz ji kya hai
    mangao mangwao daalo dalo daal""")
_VAGUE_OK = _vocabulary("""kuch bhi acha accha achha badhiya mast tasty khilao khila do dena de dedo surprise
    karo kar mujhe mujhko bhook bhukh lagi lag rahi raha hai hoon hu chalega chahiye
    chahie khana please plz ji yaar bhai namaste namaskar hello ek dum abhi""")
_BUDGET_OK = _vocabulary("""budget bajet limit mera meri ko ke ki ka tak se badha badhao
    badhado badhakar do kar karo kardo kijiye dijiye set change increase raise ab abhi
    please plz ji""")
_FIRST_THREE = {"pehla": "first", "pehli": "first", "pehle": "first", "ek": "first",
                "1": "first", "doosra": "second", "doosri": "second", "dusra": "second",
                "dusri": "second", "do": "second", "2": "second", "teesra": "third",
                "teesri": "third", "tisra": "third", "tisri": "third", "teen": "third",
                "3": "third"}  # fmt: skip
_TAKE = (
    r"(?:(?:add\s+)?(?:kar\s*do|karo|kardo|kijiye|kariye|dijiye)|add|daal\s*do|daalo|dalo"
    r"|jodo|jod\s*do"
    r"|de\s*do|dedo|dena|chahiye|chahie|chaiye|mangao|mangwao|manga\s*do|mangwa\s*do"
    r"|order\s+(?:kar\s*do|karo|kardo|kijiye)|lao|laao|bhejo|please)"
)
_SWAP = {"swap", "replace", "badal", "badlo", "badalna", "badle", "badaldo"}
_SWAP_NOISE = _SWAP | _vocabulary("""ko ki ka ke jagah se kuch koi something for with wala wale wali ek kar karo do
        dena de dedo kardo kijiye kariye dijiye it mera meri mere please plz ji zara jara
        isko ise usko ye yeh wo woh isse mein me cart dish item""")
_PRONOUNS = {
    "isko",
    "ise",
    "usko",
    "ye",
    "yeh",
    "wo",
    "woh",
    "isse",
    "it",
    "this",
    "that",
}
_WHOLE = {"order", "orders", "sab", "sabkuch", "sabhi", "everything", "all", "pura",
          "poora", "cart", "basket"}  # fmt: skip

_MILD = (
    r"(?:(?:thoda\s+)?kam\s+(?:teekha|teekhi|teekhe|mirch|mirchi|spicy)|halka|halki"
    r"|less\s+spicy|milder|mild|fika|sada)"
)
_AEN = (
    r"(?:peanuts?|groundnuts?|tree[ -]?nuts?|nuts?|cashews?|almonds?|walnuts?|dairy|milk"
    r"|lactose|shellfish|prawns?|shrimp|crab|eggs?|gluten|wheat|soy(?:a)?)"
)
_ALLERGEN_WORDS = [
    (r"\b(?:moong|mung)\s?(?:fali|phali|pholi)\b|\bsingdana\b", "peanut"),
    (r"\bkaju\b", "cashew"),
    (r"\bbadam\b", "almond"),
    (r"\bakhrot\b", "walnut"),
    (r"\bdoodh\b", "milk"),
    (r"\b(?:anda|ande)\b", "egg"),
    (r"\b(?:jhinga|jheenga|jhinge|jheenge)\b", "shrimp"),
    (r"\bkekda\b", "crab"),
    (r"\b(?:gehu|gehun|gehoon)\b", "wheat"),
]
_ONG = r"(?:pyaz|pyaaz|onion)\s+(?:(?:aur|and)\s+)?(?:lehsun|lasun|garlic)"

_VERB = re.compile(
    r"\b(?:cart\s+(?:mein|me)\s+)?(?:"
    r"(?P<add>add\s+(?:kar\s*do|karo|kardo|kijiye|kariye|kar\s+dijiye|kar\s+dena|kar\s+de)"
    r"|add|daal\s*do|daalo|dalo|daal\s+dijiye|dal\s*do|jod\s*do|jodo)"
    r"|(?P<order>order\s+(?:kar\s*do|karo|kardo|kijiye|kariye)|mang(?:a|wa)\s*do"
    r"|mang(?:a|wa)(?:o|iye)|manga|mangwa|bhej\s*do|bhejo|le\s+aao|laao|lao|de\s*do"
    r"|dedo|dena)"
    r"|(?P<want>chahiye|chahie|chaiye|chahta\s+hoon|chahta\s+hu|chahti\s+hoon"
    r"|chahti\s+hu|lena\s+hai|lunga|lungi)"
    r"|(?P<show>dikha\s*do|dikhao|dikhaiye|dikhana|bata\s*do|batao|bataiye)"
    r"|(?P<find>dhundo|dhoondo|khojo|search\s+karo)"
    r"|(?P<suggest>suggest\s+karo|sujhao|recommend\s+karo))\b"
)
_DO_TAIL = re.compile(r"\b(?:kar\s*do|kardo|karo|kijiye|kariye|kar\s+dijiye|dijiye)\b")


def _prep(text: str) -> str:
    t = text.casefold().strip()
    cur = r"(?:rs|rupees?|rupaye|rupay|rupiya|rupiye|inr)"
    t = re.sub(rf"\b{cur}\.?\s*(?=\d)", "₹", t)
    t = re.sub(rf"(\d[\d,]*)\s*{cur}\b\.?", r"₹\1", t)
    t = re.sub(r"₹\s+(?=\d)", "₹", t)
    t = re.sub(r"(?<!\d),|,(?!\d)", " ", t)
    t = re.sub(r"[!?;:()\"“”]", " ", t)
    t = re.sub(r"\.(?!\d)", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _only(tokens: set[str], allowed: frozenset[str]) -> bool:
    return bool(tokens) and tokens <= allowed


def _num(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def _target(words: str) -> str:
    kept = [
        w for w in words.split() if w not in _FILLER and w not in {"cart", "mein", "me"}
    ]
    if not kept or all(w in _PRONOUNS for w in kept):
        return "it"
    return " ".join(kept)


def _control(t: str, s: set[str]) -> str | None:
    """Whole-message commands that map onto an exact ``control`` string."""
    if "cart" in s and _only(s, _CART_OK):
        return "show my cart"
    if s & {"order", "khana", "delivery", "parcel", "track", "status"} and s & {
        "track", "status", "kahan", "kaha", "kahaan", "kidhar", "kab", "der", "time",
    } and _only(s, _TRACK_OK):  # fmt: skip
        return "track order" if "track" in s else (
            "order status" if "status" in s else "where is my order"
        )  # fmt: skip
    if s & _ARRIVE and s & {"kab", "kitna", "kitni"} and _only(s, _TRACK_OK):
        return "how long will it take"
    if _only(s, _PREVIEW_OK):
        if "checkout" in s or {"check", "out"} <= s:
            return "checkout"
        if s & {"preview", "bill", "total", "summary"}:
            return "preview order"
        if "place" in s:
            return "place order"
        if "order" in s and s & {"karo", "kar", "kardo", "kijiye", "kariye", "dijiye"}:
            return "place order"
        if "order" in s and s & {"dikhao", "dikha", "batao", "bata", "show"}:
            return "preview order"
    if _only(s, _USUAL_OK) and (
        s & {"usual", "favourite", "favorite"} or {"wahi", "roz"} <= s
    ):
        if s & {"dikhao", "batao", "bata", "kya"}:
            return "what's my usual"
        if s & {
            "order",
            "add",
            "karo",
            "kar",
            "mangao",
            "mangwao",
            "daalo",
            "dalo",
            "daal",
            "dena",
            "de",
        }:
            return "order my usual"
        return "my usual"
    if _only(s, _VAGUE_OK) and s & {
        "kuch",
        "surprise",
        "bhook",
        "bhukh",
        "khana",
        "namaste",
        "namaskar",
        "hello",
    }:
        return CLARIFY
    return None


def _follow_ups(t: str, s: set[str]) -> str | None:
    """Replies to what Genie just showed: an option, one more, a budget, a question."""
    if s & _NEG:
        return None
    words = "|".join(_FIRST_THREE)
    # "Doosra" alone picks the second option. "Do" alone does not: it also means "give".
    numbers = {"ek", "do", "teen", "1", "2", "3"}
    alone = "|".join(w for w in _FIRST_THREE if w not in numbers)
    m = re.fullmatch(
        rf"(?:option\s+)?(?:(?P<n>{words})\s+(?:number\s+)?(?:wala|wali|wale)"
        rf"|(?P<alone>{alone}))(?:\s+{_TAKE})?",
        t,
    )
    if m:
        return f"{_FIRST_THREE[m['n'] or m['alone']]} one"
    m = re.fullmatch(
        # "Haan, lekin ek aur" (yes, but one more) is an edit. It never approves an order.
        r"(?:(?:haan|han|haa|ji)\s+(?:(?:lekin|par|magar)\s+)?)?"
        rf"(?:(?P<n>{_NUM})\s+aur|aur\s+(?P<one>ek|1))(?:\s+(?P<t>.+?))??(?:\s+{_TAKE})?",
        t,
    )
    if m and not s & {"dikhao", "dikha", "batao", "bata", "suggest", "show"}:
        dish = _target(m["t"] or "")
        more = f"add {_num(m['n'] or m['one'])} more"
        return more if dish == "it" else f"{more} {dish}"
    amounts = re.findall(r"₹?(\d[\d,]*)", t)
    if (
        s & {"budget", "bajet", "limit"}
        and s
        & _vocabulary("badha badhao badhado badhakar kar karo kardo kijiye set raise")
        and len(amounts) == 1
        and _only({w for w in s if not re.search(r"\d", w)}, _BUDGET_OK)
    ):
        return f"raise budget to {amounts[0]}"
    m = re.fullmatch(
        r"(?:kya\s+)?(?:is\s*me|is\s*mein|cart\s+(?:mein|me))\s+(?:kya\s+|koi\s+)?"
        r"(?P<a>.+?)\s+(?:hai|hain|hota\s+hai|hote\s+hain)(?:\s+kya)?",
        t,
    )
    if m:
        thing = m["a"]
        for pattern, english in _ALLERGEN_WORDS:
            thing = re.sub(pattern, english, thing)
        if re.fullmatch(_AEN, thing):
            return f"does it contain {thing}"
    return None


def _edits(t: str, s: set[str]) -> str | None:
    """Quantity, removal, swap and add-by-code edits."""
    done = r"(?:kar\s*do|karo|kardo|kijiye|kariye|kar\s+dijiye|kar\s+dena|kar\s+de)"
    m = re.fullmatch(
        rf"(?:(?P<t>.+?)\s+)?(?:(?:ki|ka|ko|ke)\s+)?(?:(?:quantity|qty)\s+)?(?P<n>{_NUM})\s+{done}",
        t,
    )
    if m and not (set((m["t"] or "").split()) & _NEG):
        tgt = re.sub(r"^cart\s+(?:mein|me|ke|ka)\s+", "", m["t"] or "")
        return f"make {_target(tgt)} {_num(m['n'])}"
    m = re.fullmatch(
        r"(?:cart\s+(?:se|mein\s+se|me\s+se)\s+)?(?P<t>.+?)(?:\s+(?:ko|ki|ka|ke))?"
        r"(?:\s+(?:cart|basket)\s+(?:se|mein\s+se|me\s+se))?\s+"
        r"(?:hata\s*do|hatao|hata\s+dijiye|hata\s+dena|hata\s+de|hato|nikal\s*do|nikaal\s*do"
        r"|nikalo|nikaalo|nikal\s+dijiye|delete\s+(?:karo|kar\s*do)|remove\s+(?:karo|kar\s*do))",
        t,
    )
    if m and not (set(m["t"].split()) & _NEG):
        words = set(m["t"].split())
        if words & _WHOLE:
            return CLARIFY
        return f"remove {_target(m['t'])}"
    if s & (_SWAP | {"jagah"}) and re.search(rf"\b{_MILD}\b", t):
        target = [
            w for w in re.sub(rf"\b{_MILD}\b", " ", t).split() if w not in _SWAP_NOISE
        ]
        if not set(target) & _NEG:
            return f"swap {' '.join(target) or 'it'} for milder"
    codes = re.findall(r"\bd\d{4}\b", t)
    if len(codes) == 1:
        rest = re.sub(r"\bd\d{4}\b", " ", t)
        verbs = list(_VERB.finditer(rest))
        rest = _VERB.sub(" ", rest)
        left = [
            w for w in rest.split() if w not in _FILLER | {"mein", "me", "cart", "baar"}
        ]
        if (
            verbs
            and len(left) <= 1
            and (not left or left[0] in _NUMBERS or left[0].isdigit())
        ):
            if any(v.lastgroup in {"show", "find", "suggest"} for v in verbs):
                return f"show {codes[0]}"
            qty = _num(left[0]) if left else 1
            return f"add {qty} {codes[0]}" if qty != 1 else f"add {codes[0]}"
    return None


def _convert(t: str) -> str:
    s = set(t.split())
    if re.search(r"\b(?:do not|don['’]t|never|no need to|not now)\b", t):
        return CLARIFY
    if s & _STOP or re.search(r"\b(?:baad\s+mein|koi\s+baat)\b", t):
        return CLARIFY
    edit = _follow_ups(t, s) or _edits(t, s)
    if edit:
        return edit
    if "confirm" in s or s <= _AFFIRM:
        return CLARIFY
    control = _control(t, s)
    if control:
        return control

    # Delivery time first so "30 min" is never read as a price.
    t = re.sub(
        rf"(\d+)\s*(?:min(?:ute)?s?|mint|minat|minit|mnt)\b"
        rf"(?:\s+se\s+(?:zyada|jyada|jada)\s+{_NEG_RE}(?:\s+(?:chahiye|ho|hona chahiye))?"
        r"|\s+(?:ke\s+)?(?:andar|ander|mein|me|tak|se\s+kam|se\s+pehle))?",
        r"within \1 min",
        t,
    )

    def hours(m: re.Match) -> str:
        w = m["h"]
        n = {"aadha": 30, "aadhe": 30, "dedh": 90}.get(w)
        return f"within {n if n is not None else _num(w) * 60} min"

    t = re.sub(
        r"\b(?P<h>\d+|ek|do|aadha|aadhe|dedh)\s*(?:ghante|ghanta|ghanti|hours?|hrs?)\b"
        r"(?:\s+(?:ke\s+)?(?:andar|ander|mein|me|tak))?",
        hours,
        t,
    )
    # Budget: "300 ke andar", "₹300 tak", "300 se zyada nahi", "300 ka budget".
    amt = r"(?P<a>\d{1,3}(?:,\d{3})+|\d+)"
    t = re.sub(
        rf"₹?{amt}\s+se\s+(?:zyada|jyada|jada|upar|oopar|adhik)\s+{_NEG_RE}(?:\s+(?:chahiye|ho|hona chahiye))?",
        lambda m: "under " + m["a"].replace(",", ""),
        t,
    )

    def price(m: re.Match) -> str:
        n = m["a"].replace(",", "")
        if m["sfx"] in {"mein", "me"} and not (m["c"] or len(n) >= 3):
            return m[0]
        return f"under {n}"

    t = re.sub(
        rf"(?P<c>₹)?{amt}\s*(?:(?:ke|ki|ka)\s+)?(?P<sfx>andar|ander|neeche|niche|tak|se\s+kam|se\s+km"
        r"|(?:budget|bajet)(?:\s+(?:mein|me))?|mein|me)\b",
        price,
        t,
    )
    t = re.sub(r"\b(?:budget|bajet)\s+(?:₹)?(\d+)", r"under \1", t)
    party = re.search(
        rf"\b({_NUM})\s+(?:log|logon|logo|people|persons?|jane|bande)(?:\s+ke\s+liye)?\b",
        t,
    )
    if party:
        t = f"{t[: party.start()]} {t[party.end() :]}"

    for pattern, english in _ALLERGEN_WORDS:
        t = re.sub(pattern, english, t)
    t = re.sub(rf"\bbina\s+{_ONG}(?:\s+ke)?", "jain", t)
    t = re.sub(rf"\b{_ONG}\s+(?:ke\s+bina|{_NEG_RE}){_TAIL}", "jain", t)
    t = re.sub(
        rf"\b(?P<a>{_AEN}(?:\s+(?:aur|and|or|ya)\s+{_AEN})*)\s+(?:wala\s+|wale\s+|wali\s+)?{_NEG_RE}{_TAIL}",
        r"no \g<a>",
        t,
    )
    t = re.sub(
        rf"\bbina\s+(?P<a>{_AEN})(?:\s+(?:ke|wala|wale|wali|ka))?", r"without \g<a>", t
    )
    t = re.sub(rf"\b(?P<a>{_AEN})\s+ke\s+bina", r"without \g<a>", t)
    t = re.sub(
        rf"\b(?P<a>{_AEN})\s+se\s+(?:allergy|allergic)\b", r"allergic to \g<a>", t
    )
    t = re.sub(rf"\b(?P<a>{_AEN})\s+(?:ki|ka)\s+allergy\b", r"\g<a> allergy", t)

    spice = r"(?:teekha|teekhi|teekhe|spicy|mirch|mirchi|spice)"
    t = re.sub(
        rf"\b(?:bilkul\s+)?{spice}\s+(?:bilkul\s+)?{_NEG_RE}{_TAIL}", "not spicy", t
    )
    t = re.sub(rf"\bbina\s+{spice}(?:\s+ke)?", "not spicy", t)
    t = re.sub(
        rf"\b(?:(?:thoda\s+)?kam|halka|halki|kum)\s+{spice}(?:\s+(?:wala|wali|wale))?|\b{spice}\s+kam\b",
        "less spicy",
        t,
    )
    t = re.sub(
        r"\b(?:(?:zyada|jyada|jada|bahut|bohot|extra|thoda|tez|ekdum)\s+)?(?:teekha|teekhi|teekhe|chatpata|masaledar)\b",
        "spicy",
        t,
    )
    t = re.sub(r"\b(?:mirchi?\s+wala|zyada\s+mirchi?)\b", "spicy", t)
    t = re.sub(r"\bhal(?:ka|ki)\s+(?=khana|food|lunch|dinner|meal|nashta)", "light ", t)
    t = re.sub(r"\b(?:halka|halki|fika|sada)\b", "mild", t)

    t = re.sub(r"\bnon[\s-]?veg(?:etarian)?\b", "nonvegtoken", t)
    t = re.sub(r"\b(?:shakahari|shaakahari|pure\s+veg|veg)\b", "vegetarian", t)
    t = t.replace("nonvegtoken", "non-veg")
    t = re.sub(r"\bbhook\s+lagi\b|\bbhukh\s+lagi\b", "hungry", t)

    action, qty = "", None

    def take(m: re.Match) -> str:
        nonlocal action
        action = action or m.lastgroup or ""
        return " "

    t = _VERB.sub(take, t)
    t = _DO_TAIL.sub(" ", t)
    words = [_WORDS.get(w, w) for w in t.split() if w not in _FILLER]
    out: list[str] = []
    for w in words:
        if not out or out[-1] != w:
            out.append(w)
    if set(out) & _NEG or set(out) & _STOP or {"confirm", "cancel"} & set(out):
        return CLARIFY
    if action in {"want", "add", "order"} and len(out) > 1:
        if (out[0].isdigit() and int(out[0]) <= 99) or (
            out[0] in _NUMBERS and out[0] != "one"
        ):
            qty, out = _num(out[0]), out[1:]
        elif (
            out[-1] in _NUMBERS or (out[-1].isdigit() and int(out[-1]) <= 99)
        ) and out[-2] not in {"under", "within", "budget", "for", "₹"}:
            qty, out = _num(out[-1]), out[:-1]
    rest = " ".join(out)
    if rest and party:
        rest += f" for {_num(party[1])}"
    if not rest:
        return CLARIFY
    if action == "want":
        return f"order {qty} {rest}" if qty else f"i want {rest}"
    if action in {"add", "order"}:
        return f"{action} {qty} {rest}" if qty else f"{action} {rest}"
    if action in {"show", "find", "suggest"}:
        return f"{action} {rest}"
    return rest


def affirms(text: str) -> bool:
    """Whether a message only agrees, in words that are not a clear enough yes."""
    words = set(_prep(text).split())
    return bool(words) and words <= _GO_AHEAD


def normalize(text: str) -> str:
    """Return English the Genie intent layer understands, or ``text`` if not Hinglish."""
    if not isinstance(text, str) or not text.strip():
        return text
    t = _prep(text)
    if not any(w in _MARKERS for w in t.split()):
        return text
    return _convert(t)
