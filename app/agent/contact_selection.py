"""Voice contact selection parsing for WhatsApp disambiguation."""

import re
from typing import List, Optional, Dict, Any

_ORDINAL_PATTERNS = [
    # First
    (0, re.compile(
        r"\b(?:first|pehla|pehle|pahla|pahle|number\s*one|no\.?\s*1|#1|1st|ek|ek\s*wale?)\b",
        re.IGNORECASE,
    )),
    (0, re.compile(r"पहला|पहले|पहले\s*वाले?", re.IGNORECASE)),
    # Second
    (1, re.compile(
        r"\b(?:second|doosra|dusra|doosre|dusre|number\s*two|no\.?\s*2|#2|2nd|do)\b",
        re.IGNORECASE,
    )),
    (1, re.compile(r"दूसरा|दूसरे|दूसरे\s*वाले?", re.IGNORECASE)),
    # Third
    (2, re.compile(
        r"\b(?:third|teesra|tisra|teesre|tisre|number\s*three|no\.?\s*3|#3|3rd|teen)\b",
        re.IGNORECASE,
    )),
    (2, re.compile(r"तीसरा|तीसरे|तीसरे\s*वाले?", re.IGNORECASE)),
    # Fourth
    (3, re.compile(
        r"\b(?:fourth|chautha|chauthe|number\s*four|no\.?\s*4|#4|4th|chaar)\b",
        re.IGNORECASE,
    )),
    (3, re.compile(r"चौथा|चौथे", re.IGNORECASE)),
    # Fifth
    (4, re.compile(
        r"\b(?:fifth|paanchva|panchva|number\s*five|no\.?\s*5|#5|5th|paanch)\b",
        re.IGNORECASE,
    )),
    (4, re.compile(r"पाँचवाँ|पांचवां|पांचवें", re.IGNORECASE)),
]

_CANCEL_PATTERNS = re.compile(
    r"\b(?:cancel|abort|stop|chhodo|chhod\s*do|ruk\s*jao|nahi|mat\s*karo|band\s*karo)\b",
    re.IGNORECASE,
)

_RETRY_YES = re.compile(
    r"\b(?:yes|haan|ha|han|haan\s*ji|theek\s*hai|do\s*bara|dobara|retry|try\s*again|kar\s*do)\b",
    re.IGNORECASE,
)

_RETRY_NO = re.compile(
    r"\b(?:no|nahi|na|mat|chhodo|cancel|ruk\s*jao|band)\b",
    re.IGNORECASE,
)


def is_cancel_response(text: str) -> bool:
    t = (text or "").strip().lower()
    return bool(_CANCEL_PATTERNS.search(t))


def is_retry_yes(text: str) -> bool:
    return bool(_RETRY_YES.search((text or "").strip()))


def is_retry_no(text: str) -> bool:
    return bool(_RETRY_NO.search((text or "").strip()))


def resolve_contact_selection(user_response: str, candidates: List[Any]) -> Optional[int]:
    """
    Parse user's voice reply into a candidate index (0-based).
    Returns None if no clear selection.
    """
    if not user_response or not candidates:
        return None

    text = user_response.strip().lower()
    text = re.sub(r"[,\.!?।]+", " ", text).strip()

    # Try ordinal patterns first
    for idx, pattern in _ORDINAL_PATTERNS:
        if pattern.search(text) and idx < len(candidates):
            return idx

    # Match by candidate name or alias
    for i, cand in enumerate(candidates):
        if isinstance(cand, dict):
            name = (cand.get("candidate") or cand.get("name") or "").lower()
            aliases = [a.lower() for a in cand.get("aliases", [])]
        else:
            name = str(cand).lower()
            aliases = []
        if name and (name in text or text in name):
            return i
        for alias in aliases:
            if alias and alias in text:
                return i

    # Bare number: "1", "2", etc.
    num_match = re.search(r"\b([1-5])\b", text)
    if num_match:
        idx = int(num_match.group(1)) - 1
        if 0 <= idx < len(candidates):
            return idx

    return None


def build_disambiguation_prompt(requested_name: str, candidates: List[str]) -> str:
    """Build a natural Hindi/Hinglish spoken prompt for multiple contacts."""
    count = len(candidates)
    if count < 2:
        return f"{requested_name} ka contact nahi mila."

    short = requested_name.split()[0].capitalize() if requested_name else "Contact"
    count_words = {2: "do", 3: "teen", 4: "chaar", 5: "paanch"}.get(count, str(count))
    ordinals_hi = ["pehle", "doosre", "teesre", "chauthe", "paanchve"]

    if count == 2:
        n1 = candidates[0]
        n2 = candidates[1]
        return (
            f"{short} naam ke do contacts mile hain. "
            f"Pehle wale {n1} ko message karun ya doosre wale {n2} ko?"
        )

    parts = []
    for i, name in enumerate(candidates[:5]):
        parts.append(f"{ordinals_hi[i]} wale {name}")
    joined = ", ".join(parts[:-1]) + f" ya {parts[-1]}"
    return f"{short} naam ke {count_words} matching contacts mile hain. {joined} ko message karun?"
