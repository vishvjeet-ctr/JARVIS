import time
import logging
from typing import Dict, Any, List, Optional
from pathlib import Path
from app.tools.registry import tool_registry
from app.tools.base import ToolResult
from app.agent.memory import JarvisMemory
from app.memory.activity import ActivityMemoryService, activity_memory
from app.automation.verifier import ActionVerifier
from app.automation.recovery import ErrorRecoveryEngine

logger = logging.getLogger("JARVIS.Executor")


class TaskExecutor:
    """Orchestrates multi-step tool execution with verification and recovery."""

    def __init__(self, memory: JarvisMemory, activity_store: Optional[ActivityMemoryService] = None):
        self.memory = memory
        self.activity_store = activity_store or activity_memory
        self.verifier = ActionVerifier()
        self.recovery = ErrorRecoveryEngine()

    def execute_plan(self, plan: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Executes a list of planned tool steps in sequence."""
        if not plan:
            return {
                "status": "answered",
                "success": True,
                "completed_steps": 0,
                "spoken_summary": "Done.",
                "response": "Done.",
                "results": [],
            }

        results: List[ToolResult] = []
        step_summaries: List[str] = []
        overall_success = True

        for step in plan:
            tool_name = step.get("tool")
            args = step.get("args", {})
            execution_args = dict(args)
            # The planner adds this internal marker only after an explicit
            # confirmation flow. It is never forwarded to the filesystem tool.
            confirmed_action = bool(execution_args.pop("_confirmed", False))
            description = step.get("description", f"Step {step.get('step', 1)}")

            logger.info(f"Executing: {tool_name} with args {execution_args}")

            # Execute tool safely
            try:
                result = tool_registry.execute_tool(tool_name, execution_args, skip_safety_check=confirmed_action)
            except Exception as e:
                logger.error(f"Tool execution unhandled exception: {e}", exc_info=True)
                result = ToolResult(success=False, message="An unexpected error occurred during execution.", error=str(e))

            # If failed, attempt recovery strategy (skip user-input and ambiguity states)
            if not result.success and result.error not in (
                "ConfirmationRequired", "AmbiguousContact", "AmbiguousRecipient"
            ):
                logger.warning(f"Step '{tool_name}' failed. Attempting recovery...")
                try:
                    result = self.recovery.attempt_recovery(
                        tool_name=tool_name,
                        args=execution_args,
                        failed_result=result,
                        execute_fn=tool_registry.execute_tool,
                    )
                except Exception as rec_e:
                    logger.error(f"Recovery execution unhandled exception: {rec_e}", exc_info=True)

            results.append(result)

            # Update memory entities based on tool executed
            self._update_memory_from_result(tool_name, execution_args, result)

            if result.success:
                step_summaries.append(result.message)
            else:
                overall_success = False
                if result.error in ("AmbiguousContact", "AmbiguousRecipient"):
                    disambig_data = result.data or {}
                    self.memory.set_pending_disambiguation({
                        "matches": disambig_data.get("matches", []),
                        "action_type": "message",
                        "pending_message": disambig_data.get("pending_message") or args.get("message", ""),
                        "recipient_requested": disambig_data.get("recipient_requested") or args.get("contact", ""),
                        "channel": disambig_data.get("channel", "whatsapp"),
                    })
                    self.memory.set_pending_whatsapp_task(disambig_data)
                    return {
                        "success": False,
                        "status": "clarification",
                        "completed_steps": len(results),
                        "spoken_summary": result.message,
                        "requires_disambiguation": True,
                        "results": [r.to_dict() for r in results],
                    }
                elif result.error == "ConfirmationRequired":
                    return {
                        "success": False,
                        "completed_steps": len(results),
                        "spoken_summary": result.message,
                        "requires_confirmation": True,
                        "results": [r.to_dict() for r in results],
                    }
                elif result.data and result.data.get("recoverable"):
                    self.memory.set_pending_retry({
                        "contact": result.data.get("contact") or args.get("contact"),
                        "contact_id": result.data.get("contact_id") or args.get("contact_id"),
                        "message": result.data.get("message") or args.get("message"),
                        "selected_contact": result.data.get("selected_contact"),
                        "skip_search": True,
                    })
                    step_summaries.append(result.message)
                    break
                else:
                    step_summaries.append(result.message)
                    break

        # Generate combined spoken summary
        spoken_summary = self._synthesize_spoken_summary(step_summaries, plan, overall_success)

        return {
            "status": "answered" if overall_success else "error",
            "success": overall_success,
            "completed_steps": len([r for r in results if r.success]),
            "total_steps": len(plan),
            "spoken_summary": spoken_summary,
            "response": spoken_summary,
            "results": [r.to_dict() for r in results],
        }

    def _update_memory_from_result(self, tool_name: str, args: Dict[str, Any], result: ToolResult):
        """Updates conversational entity memory."""
        if tool_name == "call_contact":
            cid = args.get("contact_id")
            cname = args.get("contact_name")
            phone = args.get("phone", "")
            if cname:
                self.memory.set_resolved_contact({"id": cid, "name": cname, "phone": phone})
        elif tool_name == "send_whatsapp":
            contact = args.get("contact")
            cid = args.get("contact_id")
            phone = result.data.get("phone", "")
            if contact:
                self.memory.set_resolved_contact({"id": cid, "name": contact, "phone": phone})
        elif tool_name == "send_email":
            to = args.get("to")
            cid = args.get("recipient_contact_id")
            if to:
                self.memory.update_entity("last_email_recipient", to)
        elif tool_name in ["open_vscode", "create_file"]:
            filename = args.get("filename") or args.get("filepath")
            if filename:
                self.memory.update_entity("last_file", filename)
        elif tool_name in {"create_folder", "open_folder", "rename_folder", "move_folder", "copy_folder", "open_folder_in_vscode"}:
            folder_path = result.data.get("path") or result.data.get("folder")
            if folder_path:
                self.memory.update_entity("last_folder", folder_path)
        elif tool_name in {"open_file", "rename_file", "move_file", "copy_file"}:
            file_path = result.data.get("path")
            if file_path:
                self.memory.update_entity("last_file", file_path)
        elif tool_name == "open_application":
            app = args.get("name")
            if app:
                self.memory.update_entity("last_app", app)
        elif tool_name == "search_web":
            if result.success and "results" in result.data:
                self.memory.update_entity("last_search_results", result.data["results"])

        # Persistent activity memory is deliberately event-driven and records
        # only a tool's verified success. Failed launches/searches are never
        # presented later as completed personal activity.
        if result.success and result.verified:
            self._record_verified_activity(tool_name, args, result)

    def _record_verified_activity(self, tool_name: str, args: Dict[str, Any], result: ToolResult):
        data = result.data or {}
        try:
            if tool_name in {"open_website", "open_website_in_chrome", "open_url", "navigate_chrome", "find_and_open_website"}:
                url = data.get("url") or args.get("target") or args.get("url")
                self.activity_store.record_event(
                    "WEBSITE_OPENED",
                    url=url,
                    domain=data.get("domain"),
                    title=data.get("title") or data.get("name") or data.get("resolved_title") or data.get("actual_url"),
                    resolution_source=data.get("resolution_source"),
                )
            elif tool_name in {"search_google", "search_in_chrome", "search_website"}:
                self.activity_store.record_event(
                    "WEB_SEARCH",
                    url=data.get("url"),
                    domain=data.get("domain"),
                    title=data.get("query") or args.get("query"),
                    query=data.get("query") or args.get("query"),
                    site=data.get("site") or args.get("site"),
                )
            elif tool_name == "open_application":
                self.activity_store.record_event("APPLICATION_OPENED", application=data.get("app") or args.get("name"))
            elif tool_name == "close_application":
                self.activity_store.record_event("APPLICATION_CLOSED", application=args.get("name"))
            elif tool_name in ("open_vscode", "open_folder_in_vscode"):
                file_path = data.get("file") or data.get("folder") or data.get("workspace") or args.get("path")
                project_path = str(Path(file_path).parent) if file_path else args.get("directory")
                project_name = Path(project_path).name if project_path else "JARVIS_Projects"
                self.activity_store.record_event(
                    "PROJECT_ACTIVITY",
                    application="Visual Studio Code",
                    project_name=project_name,
                    project_path=project_path,
                    title=data.get("filename") or args.get("filename") or project_name,
                )
                self.activity_store.record_event("APPLICATION_OPENED", application="Visual Studio Code")
            elif tool_name == "open_notepad":
                path = data.get("path")
                if path:
                    self.activity_store.record_event("FILE_CREATED", application="Notepad", title=data.get("filename"), project_path=path)
            elif tool_name == "create_file":
                self.activity_store.record_event("FILE_CREATED", title=Path(data.get("path") or args.get("filepath", "")).name, project_path=data.get("path"))
            elif tool_name == "create_folder":
                self.activity_store.record_event("FOLDER_CREATED", title=Path(data.get("path") or args.get("name", "")).name, project_path=data.get("path"))
            elif tool_name == "delete_folder":
                self.activity_store.record_event("FOLDER_DELETED", title=Path(data.get("deleted") or data.get("path") or "").name, project_path=data.get("deleted") or data.get("path"))
            elif tool_name == "rename_folder":
                self.activity_store.record_event("FOLDER_RENAMED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"))
            elif tool_name == "move_folder":
                self.activity_store.record_event("FOLDER_MOVED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"), destination=data.get("destination"))
            elif tool_name == "copy_folder":
                self.activity_store.record_event("FOLDER_COPIED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"), destination=data.get("destination"))
            elif tool_name == "delete_file":
                self.activity_store.record_event("FILE_DELETED", title=Path(data.get("deleted") or data.get("path") or "").name, project_path=data.get("deleted") or data.get("path"))
            elif tool_name == "rename_file":
                self.activity_store.record_event("FILE_RENAMED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"))
            elif tool_name == "move_file":
                self.activity_store.record_event("FILE_MOVED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"), destination=data.get("destination"))
            elif tool_name == "copy_file":
                self.activity_store.record_event("FILE_COPIED", title=Path(data.get("path") or "").name, project_path=data.get("path"), source_path=data.get("source"), destination=data.get("destination"))
            elif tool_name == "send_whatsapp":
                contact = data.get("contact") or args.get("contact")
                summary = None
                if self.activity_store.mode == "summary":
                    summary = "Short message sent"
                elif self.activity_store.mode == "full":
                    summary = args.get("message") or data.get("message")
                self.activity_store.record_event("WHATSAPP_MESSAGE_SENT", contact_name=contact, message_summary=summary)
            elif tool_name == "send_email":
                self.activity_store.record_event("EMAIL_SENT", contact_name=args.get("to"), title=args.get("subject"), application="Email")
        except Exception as exc:
            # Memory must never block a completed user action.
            logger.warning("Activity memory event was not recorded: %s", exc)

    def _synthesize_spoken_summary(
        self,
        step_summaries: List[str],
        plan: List[Dict[str, Any]],
        overall_success: bool
    ) -> str:
        """Synthesizes a short, natural Hinglish voice response for completed steps."""
        import random

        # For a single step, prefer the tool's own human-like message if it exists,
        # otherwise build one from the plan context.
        if len(plan) == 1:
            step = plan[0]
            tool = step.get("tool", "")
            args = step.get("args", {})
            result_msg = step_summaries[0] if step_summaries else ""

            if overall_success:
                if tool in ("send_whatsapp", "send_whatsapp_message"):
                    # WhatsApp tool already returns a great Hinglish message — use it directly.
                    # e.g. "Ho gaya, Radhe Shyam ko Hi bhej diya."
                    if result_msg and ("bhej" in result_msg or "ho gaya" in result_msg.lower() or "sent" in result_msg.lower()):
                        return result_msg
                    contact = args.get("contact") or args.get("selected_contact") or "contact"
                    message = args.get("message") or ""
                    return f"Ho gaya, {contact} ko {message} bhej diya." if message else f"Ho gaya, {contact} ko message bhej diya."

                elif tool in ("open_application", "open_chrome", "open_app"):
                    app = args.get("name") or ("Chrome" if tool == "open_chrome" else "app")
                    variations = [
                        f"{app} khol diya hai. Aur kuch karna hai?",
                        f"Bilkul, {app} khol diya.",
                        f"{app} ready hai.",
                    ]
                    return random.choice(variations)

                elif tool in ("open_website", "open_website_in_chrome", "find_and_open_website"):
                    site = args.get("target") or args.get("url") or args.get("goal") or "website"
                    variations = [
                        f"{site} khol diya hai. Aur kuch karna hai?",
                        f"Bilkul, {site} khol diya.",
                        f"Ye raha {site}.",
                    ]
                    return random.choice(variations)

                elif tool == "create_folder":
                    # The tool already returns a human message; use it when available.
                    if result_msg and ("bana" in result_msg or "ho gaya" in result_msg.lower()):
                        return result_msg
                    fname = args.get("name") or "folder"
                    return f"Bilkul, {fname} folder bana diya."

                elif tool == "delete_folder":
                    if result_msg and ("delete" in result_msg or "ho gaya" in result_msg.lower()):
                        return result_msg
                    fname = args.get("name") or Path(args.get("path") or args.get("filepath") or "folder").name or "folder"
                    return f"{fname} folder delete kar diya."

                elif tool in ("search_web", "search_in_chrome", "search_google"):
                    # Web search returns the actual answer as result_msg
                    return result_msg if result_msg else "Search results mil gaye."

                elif tool in ("disable_bluetooth", "bluetooth_off"):
                    return "Bluetooth off kar diya."

                elif tool in ("enable_bluetooth", "bluetooth_on"):
                    return "Bluetooth on kar diya."

                elif tool == "lock_computer":
                    return "Computer lock kar diya."

                elif tool == "call_contact":
                    cname = args.get("contact_name") or "contact"
                    return f"{cname} ko call kar raha hoon."

                elif tool == "send_email":
                    to = args.get("to") or "recipient"
                    return f"Email {to} ko bhej diya."

                # Generic success fallback
                return result_msg if result_msg else "Ho gaya."

            else:
                # Single step failure
                return result_msg if result_msg else "Kaam nahi ho paaya. Kya main dobara try karun?"

        # Multi-step task
        if overall_success:
            actions_done = []
            for s in plan:
                t = s.get("tool")
                a = s.get("args", {})
                if t == "call_contact":
                    actions_done.append(f"{a.get('contact_name', 'contact')} ko call kiya")
                elif t in ("send_whatsapp", "send_whatsapp_message"):
                    contact = a.get("contact") or "contact"
                    msg = a.get("message") or ""
                    actions_done.append(f"{contact} ko message bheja" + (f" ({msg})" if msg else ""))
                elif t == "open_notepad":
                    actions_done.append("Notepad mein draft bana diya")
                elif t == "open_vscode":
                    actions_done.append(f"{a.get('filename', 'file')} VS Code mein khola")
                elif t == "send_email":
                    actions_done.append(f"{a.get('to', 'recipient')} ko email bheja")
                elif t in ("open_application", "open_chrome", "open_app"):
                    actions_done.append(f"{a.get('name', 'Chrome' if t == 'open_chrome' else 'app')} khola")
                elif t in ("open_website", "open_website_in_chrome", "find_and_open_website", "open_url"):
                    actions_done.append(f"{a.get('target') or a.get('url') or a.get('goal') or 'website'} khola")
                elif t == "create_folder":
                    actions_done.append(f"{a.get('name', 'folder')} folder banaya")

            if actions_done:
                if len(actions_done) == 2:
                    return f"Ho gaya — {actions_done[0]} aur {actions_done[1]}."
                else:
                    parts = ", ".join(actions_done[:-1])
                    return f"Ho gaya — {parts}, aur {actions_done[-1]}."

            return "Ho gaya, saare kaam kar diye."

        return step_summaries[-1] if step_summaries else "Kaam nahi ho paaya."

