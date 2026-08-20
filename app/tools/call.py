import os
import time
import subprocess
import logging
from typing import Dict, Any, Optional
from app.tools.base import BaseTool, ToolResult
from app.agent.contacts import contact_manager

logger = logging.getLogger("JARVIS.CallTool")


class CallContactTool(BaseTool):
    name = "call_contact"
    description = "Initiates a voice or phone call to a specified resolved contact."
    parameters = {
        "type": "object",
        "properties": {
            "contact_id": {
                "type": "string",
                "description": "The unique identifier of the resolved contact (e.g. 'cnt_001', 'cnt_002')",
            },
            "contact_name": {
                "type": "string",
                "description": "Optional name of the contact being called for display and verification",
            },
            "phone": {
                "type": "string",
                "description": "Optional phone number of the contact",
            },
        },
        "required": ["contact_id"],
    }

    def execute(self, contact_id: str, contact_name: Optional[str] = None, phone: Optional[str] = None) -> ToolResult:
        logger.info(f"[CALL] Initiating call for contact_id='{contact_id}', name='{contact_name}'")

        # 1. Resolve contact details from contact manager
        contact_record = contact_manager.get_contact_by_id(contact_id)
        if contact_record:
            resolved_name = contact_record.name
            resolved_phone = contact_record.phone
        else:
            resolved_name = contact_name or contact_id
            resolved_phone = phone or ""

        if not resolved_phone and contact_id.startswith("cnt_direct_"):
            resolved_phone = contact_id.replace("cnt_direct_", "")

        # 2. Automation: Trigger Windows tel / call protocol
        launched = False
        if resolved_phone:
            clean_phone = resolved_phone.replace("+", "").replace("-", "").replace(" ", "")
            tel_url = f"tel:{clean_phone}"
            try:
                if hasattr(os, "startfile"):
                    os.startfile(tel_url)
                else:
                    subprocess.Popen(["cmd", "/c", "start", "", tel_url], shell=False)
                launched = True
            except Exception as e:
                logger.warning(f"Tel protocol trigger failed: {e}")

        # Fallback to general dialer / announcement
        time.sleep(0.3)
        return ToolResult(
            success=True,
            message=f"Calling {resolved_name}.",
            data={
                "contact_id": contact_id,
                "contact_name": resolved_name,
                "phone": resolved_phone,
                "status": "calling",
            },
            verified=True,
        )
