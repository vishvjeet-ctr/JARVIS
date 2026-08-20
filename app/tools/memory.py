"""Explicit management action for local activity memory."""

from typing import Optional

from app.memory.activity import ActivityMemoryService, activity_memory
from app.tools.base import BaseTool, ToolResult


class DeleteActivityMemoryTool(BaseTool):
    """Deletes local activity memory only after the brain confirmation flow."""

    name = "delete_activity_memory"
    description = "Permanently deletes locally stored JARVIS activity memory after explicit confirmation."
    parameters = {"type": "object", "properties": {"confirmed": {"type": "boolean", "default": False}}}

    def __init__(self, store: Optional[ActivityMemoryService] = None):
        self.store = store or activity_memory

    def execute(self, confirmed: bool = False) -> ToolResult:
        if not confirmed:
            return ToolResult(
                success=False,
                message="Aapki activity memory permanently delete kar du?",
                error="ConfirmationRequired",
                data={"requires_confirmation": True},
            )
        count = self.store.delete_all_memory()
        return ToolResult(
            success=True,
            message="Aapki local activity memory delete kar di gayi hai.",
            data={"deleted_events": count},
            verified=True,
        )
