"""Voice selection parsing for ambiguous file and folder commands."""

import re
from typing import Any, Dict, List, Optional

from app.agent.contact_selection import resolve_contact_selection


def resolve_file_selection(user_response: str, candidates: List[Dict[str, Any]]) -> Optional[int]:
    """Resolve first/second/last and location-based Hindi/Hinglish replies."""
    if not user_response or not candidates:
        return None
    text = re.sub(r"[,\.!?।]+", " ", user_response.casefold()).strip()
    if re.search(r"\b(?:last|aakhri|akhir|last wala)\b|आखिरी", text):
        return len(candidates) - 1
    ordinal = resolve_contact_selection(text, candidates)
    if ordinal is not None:
        return ordinal
    aliases = {
        "desktop": ("desktop", "डेस्कटॉप"),
        "documents": ("documents", "document", "डॉक्यूमेंट"),
        "downloads": ("downloads", "download", "डाउनलोड"),
    }
    matches = []
    for index, candidate in enumerate(candidates):
        location = str(candidate.get("location") or candidate.get("path") or "").casefold()
        if any(token in text and token in location for tokens in aliases.values() for token in tokens):
            matches.append(index)
        name = str(candidate.get("name") or "").casefold()
        if name and (name in text or text == name):
            matches.append(index)
    matches = list(dict.fromkeys(matches))
    return matches[0] if len(matches) == 1 else None


def build_filesystem_disambiguation_prompt(target_name: str, target_type: str, candidates: List[Dict[str, Any]]) -> str:
    """Build a short, natural prompt without exposing implementation details."""
    count = len(candidates)
    type_word = "files" if target_type == "FILE" else "folders"
    count_word = {2: "do", 3: "teen", 4: "chaar", 5: "paanch"}.get(count, str(count))
    ordinals = ["Pehla", "doosra", "teesra", "chautha", "paanchva"]
    details = []
    for index, candidate in enumerate(candidates[:5]):
        details.append(f"{ordinals[index]} {candidate.get('location') or candidate.get('path')}")
    if count == 2:
        return f"{target_name} ke do {type_word} mile hain. Pehla {details[0][6:]} mein hai aur doosra {details[1][7:]} mein. Kaunsa select karun?"
    return f"{target_name} ke {count_word} matching {type_word} mile hain. " + ", ".join(details) + ". Kaunsa select karun?"
