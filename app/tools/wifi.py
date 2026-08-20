"""Real Windows Wi-Fi control tools with verification."""

import logging
import subprocess
from typing import Optional

from app.tools.base import BaseTool, ToolResult

logger = logging.getLogger("JARVIS.WiFi")


def _run_ps(command: str, timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _read_wifi_state() -> str:
    """Returns ON, OFF, or UNKNOWN."""
    try:
        result = _run_ps(
            "(Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Wi-Fi|Wireless|802.11' -or $_.Name -match 'Wi-Fi|Wireless' } | Select-Object -First 1).Status.ToString()"
        )
        status = (result.stdout or "").strip().lower()
        if not status:
            return "OFF"
        if status in {"up", "connected"}:
            return "ON"
        if status in {"down", "disconnected", "disabled", "not present", "notpresent"}:
            return "OFF"
        return status.upper()
    except Exception as exc:
        logger.warning("WiFi status lookup failed: %s", exc)
        return "UNKNOWN"


class WiFiStatusTool(BaseTool):
    name = "get_wifi_status"
    description = "Gets the real Windows Wi-Fi adapter state and verifies whether Wi-Fi is on or off."
    parameters = {"type": "object", "properties": {}}

    def execute(self, **kwargs) -> ToolResult:
        state = _read_wifi_state()
        if state == "ON":
            return ToolResult(success=True, message="WiFi state = ON", data={"status": "ON"}, verified=True)
        if state == "OFF":
            return ToolResult(success=True, message="WiFi state = OFF", data={"status": "OFF"}, verified=True)
        return ToolResult(success=False, message="WiFi state could not be determined.", data={"status": "UNKNOWN"}, error="WiFiStatusUnknown")


class EnableWiFiTool(BaseTool):
    name = "wifi_on"
    description = "Turns on the Windows Wi-Fi adapter and verifies the resulting state."
    parameters = {"type": "object", "properties": {}}

    def execute(self, **kwargs) -> ToolResult:
        aliases = ["enable_wifi", "wifi_on"]
        try:
            cmd = (
                "$n = Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Wi-Fi|Wireless|802.11' -or $_.Name -match 'Wi-Fi|Wireless' } | Select-Object -First 1; "
                "if (-not $n) { throw 'No Wi-Fi adapter found.' }; "
                "Enable-NetAdapter -Name $n.Name -Confirm:$false -ErrorAction Stop; "
                "Get-NetAdapter -Name $n.Name | Select-Object -ExpandProperty Status"
            )
            result = _run_ps(cmd, timeout=20)
            if result.returncode != 0:
                reason = (result.stderr or result.stdout or "Unknown error").strip()
                return ToolResult(success=False, message=f"WiFi on nahi ho paaya: {reason}", error=reason)
            verified = _read_wifi_state()
            if verified == "ON":
                return ToolResult(success=True, message="WiFi on kar diya.", data={"status": "ON"}, verified=True)
            return ToolResult(success=False, message="WiFi enable request complete but state unverified.", data={"status": verified}, error="WiFiEnableUnverified")
        except Exception as exc:
            logger.error("WiFi enable failed: %s", exc, exc_info=True)
            return ToolResult(success=False, message=f"WiFi on nahi ho paaya: {exc}", error=str(exc))


class DisableWiFiTool(BaseTool):
    name = "wifi_off"
    description = "Turns off the Windows Wi-Fi adapter and verifies the resulting state."
    parameters = {"type": "object", "properties": {}}

    def execute(self, **kwargs) -> ToolResult:
        try:
            cmd = (
                "$n = Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Wi-Fi|Wireless|802.11' -or $_.Name -match 'Wi-Fi|Wireless' } | Select-Object -First 1; "
                "if (-not $n) { throw 'No Wi-Fi adapter found.' }; "
                "Disable-NetAdapter -Name $n.Name -Confirm:$false -ErrorAction Stop; "
                "Get-NetAdapter -Name $n.Name | Select-Object -ExpandProperty Status"
            )
            result = _run_ps(cmd, timeout=20)
            if result.returncode != 0:
                reason = (result.stderr or result.stdout or "Access denied").strip()
                if "Access is denied" in reason or "System Error 5" in reason:
                    return ToolResult(
                        success=False,
                        message="Windows ne WiFi off karne ki permission nahi di. Administrator se run karein.",
                        error="AccessDeniedWiFiDisable",
                    )
                return ToolResult(success=False, message=f"WiFi off nahi ho paaya: {reason}", error=reason)
            verified = _read_wifi_state()
            if verified == "OFF":
                return ToolResult(success=True, message="WiFi off kar diya.", data={"status": "OFF"}, verified=True)
            return ToolResult(success=False, message="WiFi disable request complete but state unverified.", data={"status": verified}, error="WiFiDisableUnverified")
        except Exception as exc:
            logger.error("WiFi disable failed: %s", exc, exc_info=True)
            return ToolResult(success=False, message=f"WiFi off nahi ho paaya: {exc}", error=str(exc))


# Aliases matching spec naming
class WiFiOnTool(EnableWiFiTool):
    name = "enable_wifi"


class WiFiOffTool(DisableWiFiTool):
    name = "disable_wifi"
