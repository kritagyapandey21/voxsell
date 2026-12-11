"""Fast, rule-based language detection: English, Hinglish and nine Indian languages.

No LLM call: it runs on every turn, so it has to cost ~0 ms. In voice mode
Deepgram also reports a language; this heuristic is what tells Hinglish apart
from English, because romanized Hindi looks like English to most detectors.
"""
import re

# One script per language, except Devanagari, which Hindi and Marathi share.
# The Devanagari range skips the danda (U+0964-5): Bengali and Punjabi use it too.
SCRIPTS = {
    "devanagari": re.compile(r"[\u0900-\u0963\u0966-\u097F]"),
    "bn": re.compile(r"[\u0980-\u09FF]"),
    "pa": re.compile(r"[\u0A00-\u0A7F]"),
    "gu": re.compile(r"[\u0A80-\u0AFF]"),
    "ta": re.compile(r"[\u0B80-\u0BFF]"),
    "te": re.compile(r"[\u0C00-\u0C7F]"),
    "kn": re.compile(r"[\u0C80-\u0CFF]"),
    "ml": re.compile(r"[\u0D00-\u0D7F]"),
}
MARATHI_MARKERS = {
    "आहे", "आहेत", "आहात", "मला", "मी", "तुम्ही", "आम्ही", "काय", "नाही", "कसे", "कसं", "किती", "पाहिजे",
    "आणि", "माझा", "माझी", "माझे", "तुमचा", "तुमची", "तुमचे", "सांगा", "होईल", "नमस्कार", "हवं", "हवा",
}
HINDI_MARKERS = {
    "है", "हैं", "हूँ", "हूं", "मुझे", "मैं", "आप", "क्या", "नहीं", "कैसे", "कितना", "कितनी", "चाहिए",
    "और", "में", "का", "की", "से", "होगा", "बताइए", "बताओ",
}
LATIN_WORD = re.compile(r"[a-z]+")

# Common romanized-Hindi function words. Deliberately excludes words that are
# also ordinary English ("main", "par", "to", "so"), which would cause false positives.
HINGLISH_MARKERS = {
    "hai", "hain", "hoon", "hu", "kya", "kitna", "kitne", "kitni", "nahi", "nahin", "haan", "ji",
    "aap", "aapka", "aapko", "mera", "meri", "mujhe", "hum", "hamare", "hamara", "kaise", "kab",
    "karna", "karte", "karo", "kijiye", "dijiye", "chahiye", "bhi", "toh", "abhi", "theek", "thik",
    "accha", "acha", "achha", "ka", "ki", "ke", "se", "hoga", "milega", "batao", "bataiye", "boliye",
    "matlab", "yeh", "woh", "lekin", "wala", "wali", "pehla", "dusra", "dhanyavaad", "shukriya",
    "bilkul", "hisaab", "kar", "raha", "rahi", "sakte", "paisa", "mehenga", "zyada", "kuch",
}

SHORT_UTTERANCE = 3  # "ok", "yes please": too little signal to switch languages


def detect_language(text: str, previous: str = "en") -> str:
    """Return a language code ("en", "hinglish", "hi", "mr", "ta", ...). Short, ambiguous turns keep `previous`."""
    # Hindi STT output keeps English product names in Latin ("Tally से migrate कैसे होगा?"),
    # so count words, not letters: a third of the words in one Indian script decides it.
    tokens = text.split()
    counts = {name: sum(bool(pattern.search(t)) for t in tokens) for name, pattern in SCRIPTS.items()}
    script = max(counts, key=counts.get)
    if tokens and counts[script] / len(tokens) >= 1 / 3:
        return _hindi_or_marathi(tokens, previous) if script == "devanagari" else script

    words = LATIN_WORD.findall(text.lower())
    if not words:
        return previous
    hits = sum(word in HINGLISH_MARKERS for word in words)
    if hits >= 2 or (hits and hits / len(words) >= 0.2):
        return "hinglish"
    if len(words) < SHORT_UTTERANCE:
        return previous
    return "en"


def _hindi_or_marathi(tokens: list[str], previous: str) -> str:
    words = [t.strip(".,!?।\"'") for t in tokens]
    marathi = sum(w in MARATHI_MARKERS for w in words)
    hindi = sum(w in HINDI_MARKERS for w in words)
    if marathi != hindi:
        return "mr" if marathi > hindi else "hi"
    return previous if previous == "mr" else "hi"
