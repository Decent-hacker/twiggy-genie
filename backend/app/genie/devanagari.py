"""Map common Hindi-script ordering words to the Roman Hindi Genie parses.

Hindi speech recognition returns Devanagari. ``romanize`` converts a message
only when every Hindi word in it is known. A partly understood message is
returned untouched, so no word (a negation, for example) is silently lost.
"""

import re
import unicodedata

_DEVANAGARI = re.compile(r"[\u0900-\u097f]")

_WORDS = {
    "मुझे": "mujhe", "मेरा": "mera", "मेरी": "meri", "मेरे": "mere", "कुछ": "kuch",
    "और": "aur", "के": "ke", "की": "ki", "का": "ka", "को": "ko", "से": "se",
    "में": "mein", "है": "hai", "हैं": "hain", "तक": "tak", "अंदर": "andar",
    "अन्दर": "andar", "कम": "kam", "ज्यादा": "zyada", "थोड़ा": "thoda", "लिए": "liye",
    "लोगों": "logon", "लोग": "log", "बजट": "bajet", "रुपये": "rupaye", "रुपए": "rupaye",
    "रुपया": "rupaye", "मिनट": "minute", "घंटे": "ghante", "घंटा": "ghanta",
    "आधे": "aadhe", "एक": "ek", "दो": "do", "तीन": "teen", "चार": "char",
    "पांच": "paanch", "छह": "chhe", "सात": "saat", "आठ": "aath", "नौ": "nau",
    "दस": "das", "नहीं": "nahi", "नही": "nahi", "मत": "mat", "बिना": "bina",
    "बगैर": "bina", "मूंगफली": "moongfali", "काजू": "kaju", "बादाम": "badam",
    "अखरोट": "akhrot", "दूध": "doodh", "अंडा": "anda", "अंडे": "ande",
    "झींगा": "jhinga", "गेहूं": "gehu", "प्याज": "pyaz", "लहसुन": "lehsun",
    "एलर्जी": "allergy", "तीखा": "teekha", "तीखी": "teekhi", "तीखे": "teekhe",
    "मसालेदार": "masaledar", "हल्का": "halka", "मिर्च": "mirch", "वेज": "veg",
    "नॉनवेज": "non-veg", "शाकाहारी": "shakahari", "जैन": "jain", "खाना": "khana",
    "नाश्ता": "nashta", "लंच": "lunch", "डिनर": "dinner", "बिरयानी": "biryani",
    "पनीर": "paneer", "चिकन": "chicken", "डोसा": "dosa", "इडली": "idli",
    "दाल": "dal", "थाली": "thali", "चावल": "rice", "राइस": "rice", "नूडल्स": "noodles",
    "दिखाओ": "dikhao", "दिखाइए": "dikhaiye", "बताओ": "batao", "बताइए": "bataiye",
    "चाहिए": "chahiye", "मंगाओ": "mangao", "मंगवाओ": "mangwao", "मंगवा": "mangwa",
    "ऐड": "add", "एड": "add", "डालो": "daalo", "डाल": "daal", "जोड़ो": "jodo",
    "करो": "karo", "कर": "kar", "कीजिए": "kijiye", "दीजिए": "dijiye", "हटाओ": "hatao",
    "हटा": "hata", "निकालो": "nikalo", "निकाल": "nikal", "बदलो": "badlo",
    "बदल": "badal", "जगह": "jagah", "इसको": "isko", "इसे": "ise", "कार्ट": "cart",
    "ऑर्डर": "order", "आर्डर": "order", "कहां": "kahan", "कब": "kab",
    "लेकिन": "lekin",
    "आएगा": "aayega", "प्रीव्यू": "preview", "रद्द": "radd", "कैंसल": "cancel",
    "कैंसिल": "cancel", "रुको": "ruko", "मौसम": "mausam", "हिसाब": "hisaab",
    "पहला": "pehla", "पहली": "pehli", "दूसरा": "doosra", "दूसरी": "doosri",
    "तीसरा": "teesra", "तीसरी": "teesri", "वाला": "wala", "वाली": "wali",
    "इसमें": "isme", "कितना": "kitna", "समय": "time", "टाइम": "time", "लगेगा": "lagega",
}  # fmt: skip


def _key(word: str) -> str:
    # Recognisers differ on nukta and on chandrabindu versus anusvara.
    word = unicodedata.normalize("NFD", word).replace("\u093c", "")
    return word.replace("\u0901", "\u0902")


_ROMAN = {_key(word): roman for word, roman in _WORDS.items()}


def romanize(text: str) -> str:
    if not _DEVANAGARI.search(text):
        return text
    plain = "".join(
        str(unicodedata.digit(c)) if "\u0966" <= c <= "\u096f" else c for c in text
    )
    # A plain "हाँ" stays unknown here, because only the consent rules may read a yes.
    plain = re.sub(r"^\s*हा[\u0901\u0902]\s*,?\s*(?=लेकिन)", "haan ", plain)
    out = []
    for token in re.findall(r"[\u0900-\u0963\u0970-\u097f]+|[^\u0900-\u097f]+", plain):
        if _DEVANAGARI.search(token):
            roman = _ROMAN.get(_key(token))
            if roman is None:
                return text
            token = roman
        out.append(token)
    return "".join(out)
