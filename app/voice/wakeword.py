import re
from typing import Tuple
from app.config import config

WAKE_PHRASES = [
    r"\bwake\s+up[,\s]+(jarvis|jervis|javis)\b",
    r"\b(jarvis|jervis|javis)\s+wake\s+up\b",
    r"^(hey|hi|ok|hello)?\s*(jarvis|jervis|javis|jarviss|jarviz)\b",
    r"\b(jarvis|jervis|javis|jarviss|jarviz)\b",
]

SLEEP_PHRASES = [
    r"\b(sleep\s+jarvis|jarvis\s+sleep|go\s+to\s+sleep|stand\s*by|standby|so\s+jao|rest\s+karo)\b",
]


class WakeWordDetector:
    """Detects configurable wake words and wake/sleep intent."""

    def __init__(self, wake_word: str = "jarvis"):
        self.wake_word = (wake_word or config.wake_word).lower()

    def check_wake_word(self, text: str) -> Tuple[bool, str]:
        """
        Checks if text contains the wake word or phrase.
        Returns (is_detected, remaining_command_text).
        """
        if not text:
            return False, ""

        clean = text.strip()
        clean_lower = clean.lower()

        # Check wake patterns
        for pattern in WAKE_PHRASES:
            match = re.search(pattern, clean_lower)
            if match:
                end_pos = match.end()
                remainder = clean[end_pos:].strip(" ,:.!?")
                return True, remainder

        # Fallback check for configured wake word
        if self.wake_word in clean_lower:
            parts = re.split(re.escape(self.wake_word), clean, flags=re.IGNORECASE, maxsplit=1)
            remainder = parts[1].strip(" ,:.!?") if len(parts) > 1 else ""
            return True, remainder

        return False, clean

    def check_sleep_phrase(self, text: str) -> bool:
        """Checks if text contains sleep/standby command."""
        if not text:
            return False
        clean_lower = text.strip().lower()
        for pattern in SLEEP_PHRASES:
            if re.search(pattern, clean_lower):
                return True
        return False
