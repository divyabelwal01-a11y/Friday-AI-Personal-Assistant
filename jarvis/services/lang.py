
"""Tiny language detector for Hindi (Devanagari), Hinglish (Hindi in Roman letters) and English."""
import re

_DEV = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD = re.compile(r"[a-z']+")
HINGLISH = {
    "hai", "hain", "hoon", "ho", "tha", "thi", "kya", "kyun", "kyu", "kaise", "kaisa", "kaisi", "kaun", "kab", "kahan",
    "kitna", "kitne", "kitni", "mujhe", "mera", "meri", "mere", "tum", "tumhara", "aap", "apna", "apni", "hum", "humara",
    "karo", "kardo", "karna", "karke", "kar", "dijiye", "dena", "kholo", "khol", "batao", "bata", "bolo", "suno", "sunao",
    "chalao", "chalo", "dikhao", "dikha", "lagao", "bhejo", "likho", "padho", "nahi", "nahin", "haan", "han", "ji",
    "mein", "se", "ko", "ka", "ki", "ke", "par", "aur", "ya", "lekin", "abhi", "kal", "aaj", "parso", "raat", "subah",
    "shaam", "kuch", "sab", "theek", "thik", "accha", "achha", "acha", "bhai", "yaar", "wala", "wali", "liye", "bahut",
    "zyada", "thoda", "jaldi", "pehle", "baad", "phir", "wapas", "band", "chalu", "shuru", "kholna", "mat", "rukko",
    "samajh", "pata", "chahiye", "chahta", "chahti", "hoga", "hogi", "milega", "dikhta", "wahan", "yahan", "isme", "usme",
}


def detect(text):
    """Return 'hi', 'hinglish' or 'en'."""
    text = text or ""
    dev = len(_DEV.findall(text))
    letters = sum(ch.isalpha() for ch in text) or 1
    if dev / letters > 0.3:
        return "hi"
    words = _LATIN_WORD.findall(text.lower())
    if not words:
        return "en"
    hits = sum(w in HINGLISH for w in words)
    if hits >= 2 and hits / len(words) >= 0.2 or (hits >= 1 and len(words) <= 3 and hits / len(words) >= 0.5):
        return "hinglish"
    return "en"


def speech_lang(lang, preferred="en-US"):
    """BCP-47 tag a text-to-speech voice should use for a reply in `lang`."""
    if lang == "hi":
        return "hi-IN"
    if lang == "hinglish":
        return "en-IN"
    return preferred if preferred and not preferred.startswith("hi") else "en-US"


def tts_instructions(lang):
    return {"hi": "Speak natural, warm, conversational Hindi.",
            "hinglish": "Speak natural Indian Hinglish: Hindi words in Hindi pronunciation, English words in English, casual and friendly.",
            "en": "Speak natural, friendly, concise English."}[lang]
