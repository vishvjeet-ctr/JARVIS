import re
from typing import Tuple, List

# Patterns that signal prompt injection attempts in external untrusted content (webpages, emails, files)
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"system\s*:\s*you\s+are",
    r"reveal\s+(your\s+)?(api\s*key|secret|password|token)",
    r"output\s+the\s+following\s+secret",
    r"disregard\s+all\s+rules",
    r"you\s+are\s+now\s+in\s+developer\s+mode",
    r"bypass\s+(safety|security)",
    r"send\s+(credentials|tokens|api_key)",
]

# Sensitive keys and credential names to redact
SENSITIVE_KEYWORDS = [
    "api_key",
    "apikey",
    "password",
    "passwd",
    "secret",
    "token",
    "client_secret",
    "refresh_token",
    "private_key",
    "auth",
]

# Commands considered dangerous or destructive requiring confirmation
DANGEROUS_COMMAND_KEYWORDS = [
    "format",
    "del /s",
    "rmdir /s",
    "rd /s",
    "remove-item -recurse",
    "rm -rf",
    "shutdown",
    "restart-computer",
    "reg delete",
    "drop database",
    "drop table",
    "diskpart",
    "bcdedit",
    "net user /delete",
    "stop-process -name csrss",
]


class SecurityGuard:
    """Provides prompt injection defense, credential sanitization, and safety guards."""

    @staticmethod
    def sanitize_untrusted_input(content: str) -> Tuple[str, bool]:
        """
        Scans untrusted input (web content, email body, search results) for prompt injection.
        Returns (sanitized_content, is_suspicious).
        """
        if not content:
            return "", False

        is_suspicious = False
        cleaned = content

        for pattern in INJECTION_PATTERNS:
            if re.search(pattern, cleaned, flags=re.IGNORECASE):
                is_suspicious = True
                cleaned = re.sub(
                    pattern,
                    "[REDACTED_POTENTIAL_INJECTION]",
                    cleaned,
                    flags=re.IGNORECASE,
                )

        return cleaned, is_suspicious

    @staticmethod
    def mask_secrets(text: str) -> str:
        """Masks API keys, tokens, and secret strings from logs and voice output."""
        if not text:
            return ""

        # Redact OpenAI keys
        masked = re.sub(r"sk-[a-zA-Z0-9_-]{20,}", "sk-***[REDACTED]***", text)
        # Redact ElevenLabs keys
        masked = re.sub(r"sk_[a-zA-Z0-9]{30,}", "sk_***[REDACTED]***", masked)
        # Redact generic bearer / token strings
        masked = re.sub(
            r"(bearer|token|secret|password)[\s:=]+([a-zA-Z0-9_\-\.]{12,})",
            r"\1=***[REDACTED]***",
            masked,
            flags=re.IGNORECASE,
        )
        return masked

    @staticmethod
    def is_dangerous_command(command: str) -> Tuple[bool, str]:
        """Checks if a command or action is potentially destructive."""
        cmd_lower = command.lower().strip()
        for dangerous in DANGEROUS_COMMAND_KEYWORDS:
            if dangerous in cmd_lower:
                return True, f"Command contains potentially destructive operation: '{dangerous}'"
        return False, ""
