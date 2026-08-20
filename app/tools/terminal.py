import subprocess
import time
from pathlib import Path
from typing import Dict, Any, Optional
from app.tools.base import BaseTool, ToolResult
from app.agent.security import SecurityGuard


class RunCommandTool(BaseTool):
    name = "run_command"
    description = "Executes a PowerShell or system command on Windows and returns the standard output/error."
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The command line string to execute (e.g. 'dir', 'python --version', 'git status')",
            },
            "cwd": {
                "type": "string",
                "description": "Optional working directory for command execution",
            },
            "timeout_sec": {
                "type": "integer",
                "description": "Execution timeout in seconds (default: 15)",
                "default": 15,
            },
        },
        "required": ["command"],
    }

    def execute(
        self,
        command: str,
        cwd: Optional[str] = None,
        timeout_sec: int = 15,
    ) -> ToolResult:
        # Check if command contains destructive or dangerous operations
        is_dangerous, reason = SecurityGuard.is_dangerous_command(command)
        if is_dangerous:
            return ToolResult(
                success=False,
                message=f"Command is flagged as potentially dangerous ({reason}). Explicit voice confirmation required.",
                error="ConfirmationRequired",
                data={"command": command, "reason": reason, "requires_confirmation": True},
            )

        try:
            work_dir = Path(cwd) if cwd else Path.cwd()
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                cwd=str(work_dir),
            )

            stdout = (res.stdout or "").strip()
            stderr = (res.stderr or "").strip()
            combined = stdout or stderr or "Command completed with no output."

            # Mask any secrets before returning
            clean_output = SecurityGuard.mask_secrets(combined)

            # Generate short spoken snippet
            short_msg = clean_output.split("\n")[0] if clean_output else "Done."
            if len(short_msg) > 100:
                short_msg = short_msg[:97] + "..."

            return ToolResult(
                success=(res.returncode == 0),
                message=f"Output: {short_msg}",
                data={
                    "command": command,
                    "returncode": res.returncode,
                    "stdout": stdout,
                    "stderr": stderr,
                    "output": clean_output,
                },
                verified=(res.returncode == 0),
            )
        except subprocess.TimeoutExpired:
            return ToolResult(
                success=False,
                message=f"Command timed out after {timeout_sec} seconds.",
                error="TimeoutExpired",
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Command failed: {str(e)}",
                error=str(e),
            )
