"""Language detection and TTS voice selection for Hindi/Hinglish/English."""

import re
from typing import Literal

LanguageMode = Literal["hindi", "hinglish", "english"]

# Devanagari Unicode block
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
# Common Hindi words written in Latin script
_HINGLISH_MARKERS = {
    "hai", "hain", "ho", "gaya", "gayi", "karo", "kar", "karun", "karoon",
    "batao", "bata", "bhej", "bhejo", "bhejna", "kya", "kaun", "kaise",
    "kab", "kahan", "mujhe", "aap", "aapka", "aapki", "main", "mera",
    "meri", "tum", "tumhara", "ji", "sir", "madam", "nahi", "haan",
    "ha", "theek", "thik", "bilkul", "samajh", "gaya", "minute", "abhi",
    "pehle", "doosre", "teesre", "wale", "wala", "walo", "ko", "se",
    "mein", "par", "pe", "aur", "phir", "lekin", "kripya", "dhanyavaad",
    "shukriya", "kholo", "band", "chhodo", "ruk", "sun", "suno",
}


def detect_language_mode(text: str) -> LanguageMode:
    """Detect whether text should be spoken as Hindi, Hinglish, or English."""
    if not text or not text.strip():
        return "english"

    t = text.strip()
    devanagari_chars = len(_DEVANAGARI_RE.findall(t))
    total_alpha = sum(1 for c in t if c.isalpha())
    if total_alpha > 0 and devanagari_chars / total_alpha >= 0.25:
        return "hindi"

    words = re.findall(r"[a-zA-Z]+", t.lower())
    if not words:
        return "hindi" if devanagari_chars > 0 else "english"

    hinglish_hits = sum(1 for w in words if w in _HINGLISH_MARKERS)
    if hinglish_hits >= 2 or (hinglish_hits >= 1 and len(words) <= 6):
        return "hinglish"
    if devanagari_chars > 0:
        return "hindi"
    return "english"


def select_edge_voice(language_mode: LanguageMode, configured_voice: str = "") -> str:
    """Pick a single consistent JARVIS voice per language mode."""
    voice = (configured_voice or "").strip()
    # Only accept valid Edge neural voice IDs (e.g. en-US-ChristopherNeural)
    if voice and re.match(r"^[a-z]{2}-[A-Z]{2}-.+Neural$", voice):
        return voice
    if language_mode == "hindi":
        return "hi-IN-MadhurNeural"
    if language_mode == "hinglish":
        return "hi-IN-SwaraNeural"
    return "en-US-ChristopherNeural"


def preprocess_for_speech(text: str, language_mode: LanguageMode) -> str:
    """Light preprocessing so TTS sounds conversational, not robotic."""
    if not text:
        return text

    cleaned = text.strip()
    cleaned = cleaned.replace("*", "").replace("`", "").replace("#", "")
    cleaned = re.sub(r"\s+", " ", cleaned)

    # Replace overly formal Hindi phrases with natural speech
    replacements = {
        "aapke dwara pradan ki gayi jankari ke anusaar": "ji, samajh gaya",
        "operation successfully completed": "ho gaya",
        "main abhi search kar ke aapko inform karta hoon": "ek minute, main abhi check karta hoon",
        "kripya pratiksha karein": "ek minute",
        "sandesh safaltapoorvak bhej diya gaya": "ho gaya, bhej diya",
    }
    lower = cleaned.lower()
    for formal, natural in replacements.items():
        if formal in lower:
            cleaned = re.sub(re.escape(formal), natural, cleaned, flags=re.IGNORECASE)

    # Keep Devanagari as-is for Hindi; don't transliterate
    if language_mode == "english":
        return cleaned
    return cleaned
