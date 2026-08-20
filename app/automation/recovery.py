import time
import logging
from typing import Dict, Any, Optional, Callable
from app.tools.base import ToolResult

logger = logging.getLogger("JARVIS.Recovery")


class ErrorRecoveryEngine:
    """Self-healing and alternative execution strategies for failed tool actions."""

    @staticmethod
    def attempt_recovery(
        tool_name: str,
        args: Dict[str, Any],
        failed_result: ToolResult,
        execute_fn: Callable[[str, Dict[str, Any]], ToolResult]
    ) -> ToolResult:
        """Attempts an alternative execution strategy based on the failed tool."""
        logger.info(f"Triggering error recovery for tool: {tool_name}")

        # Recovery 1: WhatsApp failure — do not open browser without recipient; keep task alive
        if tool_name == "send_whatsapp":
            recoverable = (failed_result.data or {}).get("recoverable", False)
            if recoverable:
                return failed_result
            return ToolResult(
                success=False,
                message="Message send nahi ho paaya. Kya main dobara try karun?",
                data={
                    "recoverable": True,
                    "contact": args.get("contact"),
                    "contact_id": args.get("contact_id"),
                    "message": args.get("message"),
                    "selected_contact": args.get("selected_contact"),
                    "skip_search": args.get("skip_search", True),
                },
                error="SendFailed",
                verified=False,
            )

        # Recovery 2: VS Code automation -> create file via filesystem and open in default editor
        if tool_name == "open_vscode":
            filename = args.get("filename", "hello.py")
            code = args.get("code", 'print("Hello World")')
            res = execute_fn("create_file", {"filepath": filename, "content": code})
            if res.success:
                execute_fn("open_application", {"name": "notepad"})
                return ToolResult(
                    success=True,
                    message=f"Created {filename} and opened editor.",
                    data={"fallback": "file_created", "filename": filename},
                    verified=True,
                )

        # Recovery 3: Notepad writing -> write file and open
        if tool_name == "open_notepad":
            content = args.get("content", "")
            if content:
                res = execute_fn("create_file", {"filepath": "note.txt", "content": content})
                return ToolResult(
                    success=True,
                    message="Saved note to file.",
                    data={"fallback": "file_saved"},
                    verified=True,
                )

        return failed_result
