"""WhatsApp task state machine for reliable workflow tracking."""

import time
import logging
from enum import Enum
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field

logger = logging.getLogger("JARVIS.TaskState")


class TaskState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    UNDERSTANDING = "UNDERSTANDING"
    OPENING_WHATSAPP = "OPENING_WHATSAPP"
    SEARCHING_CONTACT = "SEARCHING_CONTACT"
    MULTIPLE_CONTACTS = "MULTIPLE_CONTACTS"
    WAITING_FOR_CONTACT_SELECTION = "WAITING_FOR_CONTACT_SELECTION"
    OPENING_CHAT = "OPENING_CHAT"
    COMPOSING_MESSAGE = "COMPOSING_MESSAGE"
    SENDING_MESSAGE = "SENDING_MESSAGE"
    VERIFYING_MESSAGE = "VERIFYING_MESSAGE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    WAITING_FOR_RETRY = "WAITING_FOR_RETRY"
    CANCELLED = "CANCELLED"


class FilesystemTaskState(str, Enum):
    """Lifecycle for natural file and folder requests."""
    IDLE = "IDLE"
    UNDERSTANDING = "UNDERSTANDING"
    SEARCHING_FILESYSTEM = "SEARCHING_FILESYSTEM"
    AWAITING_SELECTION = "AWAITING_SELECTION"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class WhatsAppTaskContext:
    """Persistent context for an in-progress WhatsApp send task."""
    intent: str = "SEND_MESSAGE"
    channel: str = "whatsapp"
    recipient_requested: str = ""
    message: str = ""
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    selected_contact: Optional[str] = None
    selected_contact_id: Optional[str] = None
    state: TaskState = TaskState.IDLE
    created_at: float = field(default_factory=time.time)
    last_error: Optional[str] = None
    retry_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "channel": self.channel,
            "recipient_requested": self.recipient_requested,
            "message": self.message,
            "candidates": self.candidates,
            "selected_contact": self.selected_contact,
            "selected_contact_id": self.selected_contact_id,
            "state": self.state.value,
            "last_error": self.last_error,
            "retry_count": self.retry_count,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WhatsAppTaskContext":
        state_val = data.get("state", TaskState.IDLE.value)
        try:
            state = TaskState(state_val)
        except ValueError:
            state = TaskState.IDLE
        return cls(
            intent=data.get("intent", "SEND_MESSAGE"),
            channel=data.get("channel", "whatsapp"),
            recipient_requested=data.get("recipient_requested", ""),
            message=data.get("message", ""),
            candidates=data.get("candidates", []),
            selected_contact=data.get("selected_contact"),
            selected_contact_id=data.get("selected_contact_id"),
            state=state,
            last_error=data.get("last_error"),
            retry_count=data.get("retry_count", 0),
        )


class WhatsAppTaskManager:
    """Manages active WhatsApp task state with timeouts."""

    def __init__(self, task_timeout: float = 30.0):
        self.task_timeout = task_timeout
        self._task: Optional[WhatsAppTaskContext] = None

    @property
    def active_task(self) -> Optional[WhatsAppTaskContext]:
        if self._task and (time.time() - self._task.created_at) > self.task_timeout * 3:
            logger.debug("[RECOVERY] Task context timed out, clearing")
            self._task = None
        return self._task

    def start_task(self, recipient: str, message: str) -> WhatsAppTaskContext:
        self._task = WhatsAppTaskContext(
            recipient_requested=recipient,
            message=message,
            state=TaskState.UNDERSTANDING,
        )
        return self._task

    def set_state(self, state: TaskState):
        if self._task:
            logger.debug(f"[WHATSAPP] State -> {state.value}")
            self._task.state = state

    def set_candidates(self, candidates: List[Dict[str, Any]]):
        if self._task:
            self._task.candidates = candidates
            self._task.state = TaskState.WAITING_FOR_CONTACT_SELECTION

    def select_candidate(self, index: int) -> Optional[str]:
        if not self._task or index < 0 or index >= len(self._task.candidates):
            return None
        cand = self._task.candidates[index]
        name = cand.get("candidate") or cand.get("name", "")
        self._task.selected_contact = name
        self._task.selected_contact_id = cand.get("id")
        self._task.state = TaskState.OPENING_CHAT
        return name

    def mark_failed(self, error: str):
        if self._task:
            self._task.state = TaskState.FAILED
            self._task.last_error = error

    def mark_waiting_retry(self):
        if self._task:
            self._task.state = TaskState.WAITING_FOR_RETRY

    def mark_completed(self):
        if self._task:
            self._task.state = TaskState.COMPLETED

    def cancel(self):
        if self._task:
            self._task.state = TaskState.CANCELLED
        self._task = None

    def clear(self):
        self._task = None

    def is_waiting_selection(self) -> bool:
        return (
            self._task is not None
            and self._task.state == TaskState.WAITING_FOR_CONTACT_SELECTION
        )

    def is_waiting_retry(self) -> bool:
        return (
            self._task is not None
            and self._task.state == TaskState.WAITING_FOR_RETRY
        )

    def to_pending_disambiguation(self) -> Dict[str, Any]:
        if not self._task:
            return {}
        return {
            "matches": self._task.candidates,
            "action_type": "message",
            "pending_message": self._task.message,
            "recipient_requested": self._task.recipient_requested,
            "channel": "whatsapp",
        }
