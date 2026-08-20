import json
import difflib
import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger("JARVIS.Contacts")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
CONTACTS_PATH = DATA_DIR / "contacts.json"

# Phonetic & voice-STT normalizations
NAME_PHONETIC_MAP = {
    "rage": "raj",
    "raaj": "raj",
    "raja": "raj",
    "ameet": "amit",
    "umit": "amit",
    "priya": "priya",
    "preya": "priya",
}

PRONOUNS = {"him", "her", "them", "usko", "unko", "use", "ise", "ishe", "unhe"}


@dataclass
class ContactRecord:
    id: str
    name: str
    phone: str
    email: str = ""
    aliases: List[str] = field(default_factory=list)
    type: str = "Personal"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "phone": self.phone,
            "email": self.email,
            "aliases": self.aliases,
            "type": self.type,
        }


@dataclass
class ContactResolutionResult:
    matched: bool
    contact_id: Optional[str] = None
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    confidence: float = 0.0
    is_ambiguous: bool = False
    ambiguity_prompt: Optional[str] = None
    candidate_matches: List[Dict[str, Any]] = field(default_factory=list)
    is_pronoun: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "matched": self.matched,
            "contact_id": self.contact_id,
            "name": self.name,
            "phone": self.phone,
            "email": self.email,
            "confidence": self.confidence,
            "is_ambiguous": self.is_ambiguous,
            "ambiguity_prompt": self.ambiguity_prompt,
            "candidate_matches": self.candidate_matches,
            "is_pronoun": self.is_pronoun,
        }


class ContactManager:
    """Manages address book contacts and provides high-precision resolution."""

    def __init__(self, contacts_path: Optional[Path] = None):
        self.contacts_path = contacts_path or CONTACTS_PATH
        self.contacts: List[ContactRecord] = self._load_contacts()
        self.safe_threshold: float = 0.90
        self.confirm_threshold: float = 0.70

    def _load_contacts(self) -> List[ContactRecord]:
        default_contacts = [
            ContactRecord("cnt_001", "Amit Sharma", "+919876543210", "amit.sharma@example.com", ["amit", "amit sharma", "amita"], "Mobile"),
            ContactRecord("cnt_002", "Raj Kumar", "+919876543211", "raj.kumar@example.com", ["raj", "raj kumar", "raaj", "rage"], "Work"),
            ContactRecord("cnt_003", "Raj Sharma", "+919876543212", "raj.sharma@example.com", ["raj sharma"], "Personal"),
            ContactRecord("cnt_004", "Priya Patel", "+919876543213", "priya.patel@example.com", ["priya", "priya patel"], "Personal"),
        ]

        if self.contacts_path.exists():
            try:
                with open(self.contacts_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        records = []
                        for item in data:
                            records.append(ContactRecord(
                                id=item.get("id", f"cnt_{len(records)+1:03d}"),
                                name=item.get("name", ""),
                                phone=item.get("phone", ""),
                                email=item.get("email", ""),
                                aliases=item.get("aliases", []),
                                type=item.get("type", "Personal"),
                            ))
                        return records
            except Exception as e:
                logger.warning(f"Failed to read contacts file at {self.contacts_path} ({e}), using default contacts.")

        return default_contacts

    def get_contact_by_id(self, contact_id: str) -> Optional[ContactRecord]:
        for c in self.contacts:
            if c.id == contact_id:
                return c
        return None

    def resolve_contact(self, query: str, context: Optional[Dict[str, Any]] = None) -> ContactResolutionResult:
        """
        Resolves a contact query (name, pronoun, or phone number) with strict identity isolation.
        
        Rules:
        - If query is a pronoun ('usko', 'him', etc.), resolve to active contact from context if present.
        - If query is an explicit name, NEVER use previous contact from context. Perform fresh lookup.
        - If multiple candidates match (e.g. 'Raj' -> 'Raj Kumar', 'Raj Sharma'), do NOT guess; flag ambiguity.
        """
        q_raw = query.strip()
        q_lower = q_raw.lower()

        # Handle Pronoun Follow-ups
        if q_lower in PRONOUNS:
            if context and context.get("last_resolved_contact"):
                prev = context["last_resolved_contact"]
                contact_record = self.get_contact_by_id(prev.get("id")) if prev.get("id") else None
                if contact_record:
                    return ContactResolutionResult(
                        matched=True,
                        contact_id=contact_record.id,
                        name=contact_record.name,
                        phone=contact_record.phone,
                        email=contact_record.email,
                        confidence=1.0,
                        is_pronoun=True,
                    )
                elif prev.get("name"):
                    return ContactResolutionResult(
                        matched=True,
                        contact_id=prev.get("id", "cnt_prev"),
                        name=prev.get("name"),
                        phone=prev.get("phone", ""),
                        email=prev.get("email", ""),
                        confidence=0.95,
                        is_pronoun=True,
                    )
            return ContactResolutionResult(
                matched=False,
                confidence=0.0,
                is_pronoun=True,
                ambiguity_prompt="Aap kisko contact karna chahte hain? Kripya naam batayein.",
            )

        # Handle Direct Phone Number or Email
        if q_lower.startswith("+") or (q_lower.replace("-", "").replace(" ", "").isdigit() and len(q_lower) >= 7):
            return ContactResolutionResult(
                matched=True,
                contact_id=f"cnt_direct_{q_lower}",
                name=q_raw,
                phone=q_raw,
                email="",
                confidence=1.0,
            )

        if "@" in q_lower:
            # Check if exists in contacts
            for c in self.contacts:
                if c.email.lower() == q_lower:
                    return ContactResolutionResult(
                        matched=True,
                        contact_id=c.id,
                        name=c.name,
                        phone=c.phone,
                        email=c.email,
                        confidence=1.0,
                    )
            return ContactResolutionResult(
                matched=True,
                contact_id=f"cnt_direct_email",
                name=q_raw,
                phone="",
                email=q_raw,
                confidence=1.0,
            )

        # Normalize Voice-STT variations
        norm_query = NAME_PHONETIC_MAP.get(q_lower, q_lower)

        # Score all contacts
        scored_candidates: List[Tuple[ContactRecord, float, str]] = []

        for c in self.contacts:
            c_name_lower = c.name.lower()
            c_first_name = c_name_lower.split()[0] if c_name_lower else ""
            c_aliases = [a.lower() for a in c.aliases]

            # 1. Exact full name match
            if norm_query == c_name_lower:
                scored_candidates.append((c, 1.0, "exact_full_name"))
                continue

            # 2. Exact alias match
            if norm_query in c_aliases:
                # If alias matches exactly, high score (0.95)
                scored_candidates.append((c, 0.95, "alias_match"))
                continue

            # 3. First name exact match
            if norm_query == c_first_name:
                scored_candidates.append((c, 0.90, "first_name_match"))
                continue

            # 4. Partial substring match in full name
            if norm_query in c_name_lower:
                ratio = len(norm_query) / len(c_name_lower)
                score = 0.80 + (0.10 * ratio)
                scored_candidates.append((c, score, "substring_match"))
                continue

            # 5. Fuzzy string similarity
            sim_full = difflib.SequenceMatcher(None, norm_query, c_name_lower).ratio()
            sim_first = difflib.SequenceMatcher(None, norm_query, c_first_name).ratio()
            sim_alias = max([difflib.SequenceMatcher(None, norm_query, a).ratio() for a in c_aliases], default=0.0)
            best_sim = max(sim_full, sim_first, sim_alias)

            if best_sim >= 0.70:
                scored_candidates.append((c, best_sim, "fuzzy_match"))

        # Sort candidates descending by confidence
        scored_candidates.sort(key=lambda x: x[1], reverse=True)

        if not scored_candidates:
            return ContactResolutionResult(
                matched=False,
                confidence=0.0,
                ambiguity_prompt=f"Mujhe '{query}' naam ka koi contact nahi mila.",
            )

        # Check Ambiguity: If multiple candidates share top score or are within 0.05 of each other
        top_contact, top_score, match_type = scored_candidates[0]
        close_candidates = [
            cand for cand, score, mtype in scored_candidates
            if (top_score - score) <= 0.06 and score >= 0.85
        ]

        if len(close_candidates) > 1:
            candidate_dicts = [c.to_dict() for c in close_candidates]
            names_list = " ya ".join([f"{c.name}" for c in close_candidates])
            ambiguity_prompt = f"Mujhe {norm_query.capitalize()} naam ke multiple contacts mile hain: {names_list}. Kaunse {norm_query.capitalize()} ko call karun?"
            return ContactResolutionResult(
                matched=False,
                confidence=top_score,
                is_ambiguous=True,
                ambiguity_prompt=ambiguity_prompt,
                candidate_matches=candidate_dicts,
            )

        # Single distinct match
        if top_score >= self.confirm_threshold:
            return ContactResolutionResult(
                matched=True,
                contact_id=top_contact.id,
                name=top_contact.name,
                phone=top_contact.phone,
                email=top_contact.email,
                confidence=top_score,
                is_ambiguous=False,
                candidate_matches=[top_contact.to_dict()],
            )

        return ContactResolutionResult(
            matched=False,
            confidence=top_score,
            ambiguity_prompt=f"Kripya clarify karein: kya aap {top_contact.name} ko contact karna chahte hain?",
            candidate_matches=[top_contact.to_dict()],
        )


# Global singleton contact resolver
contact_manager = ContactManager()
