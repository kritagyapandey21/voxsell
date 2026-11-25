"""Fast, rule-based language detection: English / Hindi / Hinglish.

No LLM call: it runs on every turn, so it has to cost ~0 ms. In voice mode
Deepgram also reports a language; this heuristic is what tells Hinglish apart
from English, because romanized Hindi looks like English to most detectors.
"""
import re

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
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
    """Return "hi", "hinglish" or "en". Short, ambiguous turns keep `previous`."""
    # Hindi STT output keeps English product names in Latin ("Tally से migrate कैसे होगा?"),
    # so count words, not letters: a third of the words in Devanagari means Hindi.
    tokens = text.split()
    if tokens and sum(bool(DEVANAGARI.search(t)) for t in tokens) / len(tokens) >= 1 / 3:
        return "hi"

    words = LATIN_WORD.findall(text.lower())
    if not words:
        return previous
    hits = sum(word in HINGLISH_MARKERS for word in words)
    if hits >= 2 or (hits and hits / len(words) >= 0.2):
        return "hinglish"
    if len(words) < SHORT_UTTERANCE:
        return previous
    return "en"
