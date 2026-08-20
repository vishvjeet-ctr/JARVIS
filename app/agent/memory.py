import time
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from app.agent.profile import profile_manager


@dataclass
class ConversationTurn:
    role: str  # "user" | "assistant" | "system" | "tool"
    content: str
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)


class JarvisMemory:
    """Manages short-term conversational context, entity tracking, contact isolation, and session state."""

    def __init__(self, conversation_timeout: float = 15.0):
        self.conversation_timeout = conversation_timeout
        self.history: List[ConversationTurn] = []
        self.entities: Dict[str, Any] = {
            "last_resolved_contact": None,  # Dict: {id, name, phone, email}
            "last_contact": None,           # str (name only)
            "last_email_recipient": None,
            "last_file": None,
            "last_folder": None,
            "last_app": None,
            "last_url": None,
            "last_search_query": None,
            "last_search_results": [],
            "last_command_output": None,
            "pending_confirmation": None,
            "pending_disambiguation": None,
            "pending_whatsapp_task": None,
            "pending_retry": None,
            "pending_filesystem_task": None,
        }
        self.last_interaction_time: float = 0.0

    def record_interaction(self, role: str, content: str, metadata: Optional[Dict[str, Any]] = None):
        """Records a new conversational turn and updates timestamp."""
        turn = ConversationTurn(role=role, content=content, metadata=metadata or {})
        self.history.append(turn)
        # Keep last 50 turns to keep context fast and focused
        if len(self.history) > 50:
            self.history = self.history[-50:]
        self.last_interaction_time = time.time()

    def is_in_conversation_window(self) -> bool:
        """Returns True if the user interacted within the conversational window timeout."""
        if self.last_interaction_time <= 0:
            return False
        return (time.time() - self.last_interaction_time) <= self.conversation_timeout

    def update_entity(self, key: str, value: Any):
        """Updates a remembered entity."""
        if key in self.entities:
            self.entities[key] = value

    def get_entity(self, key: str, default: Any = None) -> Any:
        """Retrieves a remembered entity."""
        return self.entities.get(key, default)

    def set_resolved_contact(self, contact_info: Dict[str, Any]):
        """Sets the active resolved contact for subsequent pronoun follow-ups."""
        self.entities["last_resolved_contact"] = contact_info
        if "name" in contact_info:
            self.entities["last_contact"] = contact_info["name"]

    def get_resolved_contact(self) -> Optional[Dict[str, Any]]:
        """Returns the currently active resolved contact info if any."""
        return self.entities.get("last_resolved_contact")

    def set_pending_confirmation(self, action_plan: Dict[str, Any], prompt_message: str):
        """Sets an action that is awaiting user confirmation."""
        self.entities["pending_confirmation"] = {
            "plan": action_plan,
            "prompt": prompt_message,
            "timestamp": time.time(),
        }

    def clear_pending_confirmation(self):
        """Clears pending confirmation."""
        self.entities["pending_confirmation"] = None

    def get_pending_confirmation(self) -> Optional[Dict[str, Any]]:
        """Returns pending confirmation if active and not timed out."""
        conf = self.entities.get("pending_confirmation")
        if conf and (time.time() - conf.get("timestamp", 0) <= 60.0):
            return conf
        self.entities["pending_confirmation"] = None
        return None

    def set_pending_disambiguation(self, data: Dict[str, Any]):
        """Sets active disambiguation state (e.g. choice between multiple contacts)."""
        self.entities["pending_disambiguation"] = {
            "data": data,
            "timestamp": time.time(),
        }

    def get_pending_disambiguation(self) -> Optional[Dict[str, Any]]:
        conf = self.entities.get("pending_disambiguation")
        if conf and (time.time() - conf.get("timestamp", 0) <= 60.0):
            return conf.get("data")
        self.entities["pending_disambiguation"] = None
        return None

    def clear_pending_disambiguation(self):
        self.entities["pending_disambiguation"] = None

    def set_pending_whatsapp_task(self, data: Dict[str, Any]):
        self.entities["pending_whatsapp_task"] = {
            "data": data,
            "timestamp": time.time(),
        }

    def get_pending_whatsapp_task(self) -> Optional[Dict[str, Any]]:
        conf = self.entities.get("pending_whatsapp_task")
        if conf and (time.time() - conf.get("timestamp", 0) <= 120.0):
            return conf.get("data")
        self.entities["pending_whatsapp_task"] = None
        return None

    def clear_pending_whatsapp_task(self):
        self.entities["pending_whatsapp_task"] = None

    def set_pending_retry(self, data: Dict[str, Any]):
        self.entities["pending_retry"] = {
            "data": data,
            "timestamp": time.time(),
        }

    def get_pending_retry(self) -> Optional[Dict[str, Any]]:
        conf = self.entities.get("pending_retry")
        if conf and (time.time() - conf.get("timestamp", 0) <= 60.0):
            return conf.get("data")
        self.entities["pending_retry"] = None
        return None

    def clear_pending_retry(self):
        self.entities["pending_retry"] = None

    def set_pending_filesystem_task(self, data: Dict[str, Any]):
        """Preserves the original filesystem action while awaiting a voice choice."""
        self.entities["pending_filesystem_task"] = {
            "data": data,
            "timestamp": time.time(),
        }

    def get_pending_filesystem_task(self) -> Optional[Dict[str, Any]]:
        pending = self.entities.get("pending_filesystem_task")
        if pending and (time.time() - pending.get("timestamp", 0) <= 60.0):
            return pending.get("data")
        self.entities["pending_filesystem_task"] = None
        return None

    def clear_pending_filesystem_task(self):
        self.entities["pending_filesystem_task"] = None

    def get_context_summary(self) -> str:
        """Generates a concise context string for the AI reasoning engine."""
        lines = []
        active_contact = self.entities.get("last_resolved_contact")
        if active_contact:
            lines.append(f"Active Conversation Contact: {active_contact.get('name')} (ID: {active_contact.get('id')})")
        if self.entities["last_app"]:
            lines.append(f"Last App: {self.entities['last_app']}")
        if self.entities["last_file"]:
            lines.append(f"Last File: {self.entities['last_file']}")
        if self.entities["last_search_results"]:
            results_str = ", ".join(
                [f"[{i+1}] {r.get('title', '')}" for i, r in enumerate(self.entities["last_search_results"][:3])]
            )
            lines.append(f"Recent Search Results: {results_str}")

        # Recent conversation turns
        recent_turns = self.history[-6:]
        turn_lines = [f"{t.role.capitalize()}: {t.content}" for t in recent_turns]

        summary = "Entity Context:\n" + ("\n".join(lines) if lines else "None")
        summary += "\n\nRecent Dialogue:\n" + ("\n".join(turn_lines) if turn_lines else "None")
        return summary

    def clear(self):
        """Clears conversational history and entities."""
        self.history.clear()
        for k in self.entities:
            self.entities[k] = None if not isinstance(self.entities[k], list) else []
        self.last_interaction_time = 0.0
