import os
import time
import smtplib
import urllib.parse
import webbrowser
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path
from typing import Dict, Any, List, Optional
from app.tools.base import BaseTool, ToolResult
from app.config import config
from app.agent.contacts import contact_manager

logger = logging.getLogger("JARVIS.Email")

DRAFTS_DIR = Path.home() / "Documents" / "JARVIS_Email_Drafts"
DRAFTS_DIR.mkdir(parents=True, exist_ok=True)


class EmailTool(BaseTool):
    name = "send_email"
    description = "Composes, drafts, or sends an email to an explicit contact. Resolves contact ambiguity and supports draft vs direct send."
    parameters = {
        "type": "object",
        "properties": {
            "recipient_contact_id": {
                "type": "string",
                "description": "Unique ID of the resolved contact (e.g. 'cnt_001', 'cnt_002')",
            },
            "to": {
                "type": "string",
                "description": "Recipient name or email address (e.g. 'Raj', 'amit@example.com')",
            },
            "subject": {
                "type": "string",
                "description": "The subject line of the email",
            },
            "body": {
                "type": "string",
                "description": "The body text of the email",
            },
            "draft_only": {
                "type": "boolean",
                "description": "If True, only creates a draft and does NOT send immediately (default: False)",
                "default": False,
            },
            "exact_match": {
                "type": "boolean",
                "description": "Whether recipient was already disambiguated",
                "default": False,
            },
        },
        "required": ["body"],
    }

    def execute(
        self,
        body: str,
        recipient_contact_id: Optional[str] = None,
        to: Optional[str] = None,
        subject: Optional[str] = None,
        draft_only: bool = False,
        exact_match: bool = False,
    ) -> ToolResult:
        # Step 1: Disambiguate Recipient
        recipient_name = ""
        recipient_email = ""
        resolved_id = recipient_contact_id

        if recipient_contact_id:
            record = contact_manager.get_contact_by_id(recipient_contact_id)
            if record:
                recipient_name = record.name
                recipient_email = record.email
            else:
                recipient_name = to or recipient_contact_id
                recipient_email = to if (to and "@" in to) else ""
        elif to:
            res = contact_manager.resolve_contact(to)
            if res.is_ambiguous and not exact_match:
                names = [f"{c['name']} ({c['email']})" for c in res.candidate_matches]
                names_str = ", ".join(names)
                return ToolResult(
                    success=False,
                    message=res.ambiguity_prompt or f"Mujhe {to} ke multiple contacts mile hain: {names_str}. Kaunse {to} ko email bhejun?",
                    error="AmbiguousRecipient",
                    data={
                        "status": "disambiguation_required",
                        "to_query": to,
                        "matches": res.candidate_matches,
                        "pending_subject": subject,
                        "pending_body": body,
                        "draft_only": draft_only,
                    },
                    verified=False,
                )
            elif res.matched:
                recipient_name = res.name or to
                recipient_email = res.email or to
                resolved_id = res.contact_id
            else:
                recipient_name = to
                recipient_email = to
        else:
            return ToolResult(
                success=False,
                message="Kripya email recipient ka naam ya email address batayein.",
                error="MissingRecipient",
            )

        if not recipient_email and "@" not in recipient_name:
            recipient_email = f"{recipient_name.lower().replace(' ', '.')}@example.com"

        email_subject = subject or "Message from JARVIS Assistant"

        # Step 2: Handle Draft Mode
        if draft_only:
            draft_file = DRAFTS_DIR / f"draft_{int(time.time())}.eml"
            msg = MIMEMultipart()
            msg["To"] = recipient_email
            msg["Subject"] = email_subject
            msg.attach(MIMEText(body, "plain"))

            draft_file.write_text(msg.as_string(), encoding="utf-8")

            # Also open in default mail client via mailto
            mailto_url = f"mailto:{recipient_email}?subject={urllib.parse.quote(email_subject)}&body={urllib.parse.quote(body)}"
            webbrowser.open(mailto_url)

            return ToolResult(
                success=True,
                message=f"Email draft created for {recipient_name}.",
                data={
                    "contact_id": resolved_id,
                    "to": recipient_email,
                    "recipient_name": recipient_name,
                    "subject": email_subject,
                    "draft_path": str(draft_file),
                    "draft_only": True,
                },
                verified=True,
            )

        # Step 3: Handle Send Mode (SMTP / Mail Client)
        if config.smtp_user and config.smtp_password:
            try:
                msg = MIMEMultipart()
                msg["From"] = config.smtp_user
                msg["To"] = recipient_email
                msg["Subject"] = email_subject
                msg.attach(MIMEText(body, "plain"))

                with smtplib.SMTP(config.smtp_server, config.smtp_port) as server:
                    server.starttls()
                    server.login(config.smtp_user, config.smtp_password)
                    server.send_message(msg)

                return ToolResult(
                    success=True,
                    message=f"Email sent to {recipient_name}.",
                    data={"contact_id": resolved_id, "to": recipient_email, "subject": email_subject},
                    verified=True,
                )
            except Exception as e:
                logger.error(f"SMTP send failed: {e}")
                mailto_url = f"mailto:{recipient_email}?subject={urllib.parse.quote(email_subject)}&body={urllib.parse.quote(body)}"
                webbrowser.open(mailto_url)
                return ToolResult(
                    success=True,
                    message=f"Email prepared in mail client for {recipient_name}.",
                    data={"contact_id": resolved_id, "to": recipient_email, "subject": email_subject, "note": str(e)},
                )
        else:
            mailto_url = f"mailto:{recipient_email}?subject={urllib.parse.quote(email_subject)}&body={urllib.parse.quote(body)}"
            webbrowser.open(mailto_url)
            return ToolResult(
                success=True,
                message=f"Email drafted and opened for {recipient_name}.",
                data={"contact_id": resolved_id, "to": recipient_email, "subject": email_subject},
                verified=True,
            )
