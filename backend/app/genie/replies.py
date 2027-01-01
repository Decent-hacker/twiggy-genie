"""Roman Hindi (Hinglish) wording for Genie's fixed English replies.

``in_hinglish`` is a pure text function. It recognises only the exact sentences
in ``app/genie/locales/en.py`` and returns every other line unchanged.

Rules every template follows:
* Numbers, amounts and other dynamic values are copied through untouched.
* The command words the user must type (``yes``, ``no``) stay in English.
* Dish and restaurant names are copied, never translated. Option lines stay as
  they are.
"""

import re

from app.genie.locales.en import REPLIES

# The same keys and {values} as the English replies.
ROMAN = {
    # Cart, preview and consent
    "cart_empty": "Aapka cart khaali hai.",
    "cart_empty_which": "Aapka cart khaali hai. Kya khane ka mann hai?",
    "cart_empty_eta": "Aapka cart khaali hai, isliye abhi time nahi bata sakta. Kya khane ka mann hai?",
    "preview_ask": "Order kar doon? Confirm karne ke liye yes bolein, ya badalne ke liye no.",
    "preview_ask_again": "Yeh ₹2,000 se upar hai, isliye ek baar aur pooch raha hoon. Order karne ke liye please dobara yes bolein.",
    "order_placed": "Order place ho gaya! Total ₹{total} hai. Jab chahein, mujhse track karne ko bol dijiye.",
    "not_placed": "Koi baat nahi. Order place nahi kiya, aur aapka cart waisa hi hai.",
    "no_changes": "Theek hai, aapka order waisa hi rahega.",
    # Orders
    "no_order": "Is chat mein track ya cancel karne ke liye koi order nahi hai.",
    "cart_eta": "Order karne ke lagbhag {eta} minute baad aap tak pahunch jana chahiye. Ready ho to “checkout” bolein.",
    "no_usual": "Abhi aapka koi purana order nahi hai, isliye aapki pasand nahi pata. Kya khane ka mann hai?",
    # Questions
    "which_dish": "Kya khane ka mann hai, koi dish ya koi cuisine?",
    "which_listed": "List mein se kaunsa add karun?",
    "which_option": "Inmein se kya pasand aaya?",
    "which_other": "Aur kaunsi dish dhoondhun?",
    "which_replace": "Kaunsi dish badal doon?",
    "which_remove": "Kaunsa hata doon?",
    "how_many_set": "Kitne portions kar doon?",
    "how_many": "Kitne portions chahiye?",
    # Budget and time
    "time_set": "Theek hai, is chat mein {eta} minute ya usse kam wali dishes hi dikhaunga.",
    "budget_set": "Theek hai, is chat ke liye aapka budget ab ₹{budget} hai.",
    "budget_cart_over": "Lekin aapka cart ₹{total} ka hai, isliye checkout se pehle use thoda kam karna hoga.",
    "over_budget": "Yeh aapke ₹{budget} ke budget se upar ja raha hai. Portions thode kam kar dein?",
    "limit_hint": "Aapne is chat mein ₹{budget} ki limit batayi thi. Badalna ho to “raise my budget to ₹{need}” bolein.",
    # Several dishes at once
    "several_missing": "₹{budget} ke andar aapki diet aur limits ke hisaab se {dish} nahi mila, isliye maine kuch add nahi kiya. Iski jagah kya lenge?",
    "several_missing_here": "Aapke cart wale restaurant mein ₹{budget} ke andar aapki diet aur limits ke hisaab se {dish} nahi mila, isliye maine kuch add nahi kiya. Iski jagah kya lenge?",
    "several_over": "Sab milakar kam se kam ₹{total} hoga, jo aapke ₹{budget} ke budget se upar hai. Portions thode kam kar dein?",
    "several_none": "Ek order ek hi restaurant se aata hai, aur abhi khule kisi restaurant mein aapki limits ke andar yeh sab saath nahi mil raha. Kaunsi dish se shuru karun?",
    "unknown_added_nothing": "{dish} kisi menu mein nahi mila, isliye maine kuch add nahi kiya. Iski jagah kya lenge?",
    # Nothing matches
    "no_match": "₹{budget} ke andar aapki diet aur limits ke hisaab se kuch nahi mila.",
    "unknown_dish": "{dish} kisi menu mein nahi mila.",
    "lists_allergen": "Isme {allergens} hai, jo aap avoid karte hain.",
    "not_sold": "{dish} abhi {city} mein nahi milta.",
    "not_on_menu": "{dish} {restaurant} ke menu mein nahi hai.",
    "not_on_cart_menu": "Aapka cart {restaurant} se hai, aur wahan ke menu mein {dish} nahi hai.",
    "diet_conflict": "Yeh aapki diet ke hisaab se bhi theek nahi hai.",
    "unsafe": "{dish} aapki diet ya allergy ke hisaab se theek nahi hai, isliye maine use nahi dikhaya.",
    "not_spicy": "Yahan itna teekha {dish} nahi hai, par yeh sabse kareeb hain.",
    "not_mild": "Yahan itna halka {dish} nahi hai, par yeh sabse kareeb hain.",
    "too_slow": "Sabse jaldi wale {dish} mein bhi {need} minute lagenge, jo aapki {eta} minute ki limit se zyada hai. Ruk sakte hain to “allow {need} minutes” bolein.",
    "too_costly": "Sabse sasta {dish} bhi ₹{need} ka hai, jo aapki ₹{budget} ki limit se upar hai.",
    "too_costly_total": "{quantity} × {dish} ke saath total kam se kam ₹{need} hoga, jo aapki ₹{budget} ki limit se upar hai.",
    "too_costly_profile": "Sabse sasta {dish} bhi ₹{need} ka hai, jo aapke profile ke ₹{budget} ke budget se upar hai.",
    "too_costly_profile_total": "{quantity} × {dish} ke saath total kam se kam ₹{need} hoga, jo aapke profile ke ₹{budget} ke budget se upar hai.",
    "too_many_portions": "In filters ke saath {quantity} portions aapke ₹{budget} ke budget mein nahi aa rahe. Thode kam kar dein?",
    "nothing_fits": "Yeh sab limits ek saath poori nahi ho rahi. Kaunsi limit badalna chahenge?",
    # How spicy or sweet a dish should be
    "taste_ask_spicy": "{dish} kitna teekha chahiye: kam teekha, menu jaisa ya zyada teekha?",
    "taste_ask_sweet": "{dish} kitna meetha chahiye: kam meetha, menu jaisa ya zyada meetha?",
    "taste_dropped": "Theek hai, maine add nahi kiya.",
    "taste_left": "Maine {dish} add nahi kiya hai.",
}
_CART = "Total ₹{total}, aur aap tak pahunchne mein lagbhag {eta} minute lagenge."
_STATUS = {
    "placed": "Aapka order place ho gaya hai.",
    "accepted": "Aapka order restaurant ne accept kar liya hai.",
    "preparing": "Aapka order ban raha hai.",
    "out_for_delivery": "Aapka order delivery ke liye nikal chuka hai.",
    "delivered": "Aapka order deliver ho gaya hai.",
    "cancelled": "Aapka order cancel ho gaya hai.",
}
_STATUS_ETA = " Checkout par {eta} minute ka estimate tha."
_NUMBERS = {"total", "eta", "budget", "need", "quantity"}


def _pattern(english: str) -> str:
    """The English sentence as a regular expression, with a group per {value}."""
    seen: set[str] = set()

    def group(match: re.Match) -> str:
        name = match[1]
        if name in seen:
            return f"(?P={name})"
        seen.add(name)
        # A name ends before the next sentence starts.
        value = r"[\d,]+" if name in _NUMBERS else r"(?:(?!\. ).)+?"
        return f"(?P<{name}>{value})"

    return re.sub(r"\\\{(\w+)\\\}", group, re.escape(english))


def _sentences() -> list[tuple[re.Pattern, str]]:
    known = []
    for key, roman in ROMAN.items():
        known.append((REPLIES[key].removeprefix("{cart} "), roman))
    for key, roman in _STATUS.items():
        status = REPLIES["status_" + key]
        for name, extra in (("order_status", ""), ("order_status_eta", _STATUS_ETA)):
            known.append((REPLIES[name].replace("{status}", status), roman + extra))
    # "Your cart is empty. What …?" is tried before "Your cart is empty."
    known.sort(key=lambda pair: -len(pair[0]))
    return [(re.compile(_pattern(en) + r"(?= |$)"), roman) for en, roman in known]


_KNOWN = _sentences()
# The numbers come last, so a dish name that looks like a total stays a name.
_IN_CART = re.compile(
    r"(?P<lines>.+)"
    + _pattern(REPLIES["cart"].removeprefix("{lines}"))
    + r"(?: (?P<rest>.+))?"
)


def _translate(text: str) -> str | None:
    """Every sentence in Roman Hindi, or nothing if one of them is not known."""
    for pattern, roman in _KNOWN:
        if match := pattern.match(text):
            done, rest = roman.format(**match.groupdict()), text[match.end() :]
            if not rest:
                return done
            if (more := _translate(rest[1:])) is not None:
                return f"{done} {more}"
    return None


def _line(text: str) -> str:
    cart = _IN_CART.fullmatch(text)
    if not cart:
        return _translate(text) or text
    told = f"{cart['lines']}. {_CART.format(**cart.groupdict())}"
    if not cart["rest"]:
        return told
    rest = _translate(cart["rest"])
    return f"{told} {rest}" if rest else text


def in_hinglish(reply: str) -> str:
    """The Roman Hindi version of Genie's own sentences. Other lines stay as is."""
    return "\n".join(map(_line, reply.split("\n")))
