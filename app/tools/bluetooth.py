import json
import logging
import subprocess
from typing import Optional

from app.tools.base import BaseTool, ToolResult

logger = logging.getLogger("JARVIS.Bluetooth")


class BluetoothStatusTool(BaseTool):
    name = "get_bluetooth_status"
    description = "Gets the real Windows Bluetooth adapter state and verifies whether Bluetooth is on or off."
    parameters = {
        "type": "object",
        "properties": {},
    }

    def execute(self, **kwargs) -> ToolResult:
        state = self._read_state()
        if state == "OFF":
            return ToolResult(success=True, message="Bluetooth state = OFF", data={"status": "OFF", "verified": True}, verified=True)
        if state == "ON":
            return ToolResult(success=True, message="Bluetooth state = ON", data={"status": "ON", "verified": True}, verified=True)
        return ToolResult(success=False, message="Bluetooth state could not be determined.", data={"status": "UNKNOWN"}, error="BluetoothStatusUnknown")

    def _read_state(self) -> str:
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                "Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Bluetooth' -or $_.Name -match 'Bluetooth' } | Select-Object -First 1 | ForEach-Object { $_.Status.ToString() }",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            status = (result.stdout or "").strip()
            if not status:
                return "OFF"
            if status.lower() in {"up", "connected"}:
                return "ON"
            if status.lower() in {"disconnected", "down", "notpresent", "not present", "disabled"}:
                return "OFF"
            return status.upper()
        except Exception as e:
            logger.warning(f"Bluetooth status lookup failed: {e}")
            return "UNKNOWN"


class EnableBluetoothTool(BaseTool):
    name = "enable_bluetooth"
    description = "Enables the Windows Bluetooth adapter if available and verifies the resulting state."
    parameters = {"type": "object", "properties": {}}

    def execute(self, **kwargs) -> ToolResult:
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                "$n = Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Bluetooth' -or $_.Name -match 'Bluetooth' } | Select-Object -First 1; if (-not $n) { throw 'No Bluetooth adapter found.' }; Enable-NetAdapter -Name $n.Name -Confirm:$false -ErrorAction Stop; Get-NetAdapter -Name $n.Name | Select-Object -ExpandProperty Status",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            stdout = (result.stdout or "").strip()
            stderr = (result.stderr or "").strip()
            if result.returncode != 0:
                reason = stderr or stdout or "Unknown Windows error"
                return ToolResult(success=False, message=f"Bluetooth could not be enabled: {reason}", data={"status": "UNKNOWN"}, error=reason)
            status = self._normalize_status(stdout)
            if status == "ON":
                return ToolResult(success=True, message="Bluetooth state = ON", data={"status": "ON", "verified": True}, verified=True)
            return ToolResult(success=False, message=f"Bluetooth enable request returned status '{stdout or 'UNKNOWN'}'.", data={"status": status}, error="BluetoothEnableFailed")
        except Exception as e:
            logger.error(f"Bluetooth enable failed: {e}", exc_info=True)
            return ToolResult(success=False, message=f"Bluetooth could not be enabled: {str(e)}", data={"status": "UNKNOWN"}, error=str(e))

    @staticmethod
    def _normalize_status(value: str) -> str:
        val = (value or "").strip().lower()
        if val in {"up", "connected"}:
            return "ON"
        if val in {"down", "disconnected", "disabled", "not present", "notpresent"}:
            return "OFF"
        return val.upper() if val else "UNKNOWN"


class DisableBluetoothTool(BaseTool):
    name = "disable_bluetooth"
    description = "Disables the Windows Bluetooth adapter if permitted by the system and verifies the state afterwards."
    parameters = {"type": "object", "properties": {}}

    def execute(self, **kwargs) -> ToolResult:
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                "$n = Get-NetAdapter | Where-Object { $_.InterfaceDescription -match 'Bluetooth' -or $_.Name -match 'Bluetooth' } | Select-Object -First 1; if (-not $n) { throw 'No Bluetooth adapter found.' }; Disable-NetAdapter -Name $n.Name -Confirm:$false -ErrorAction Stop; Get-NetAdapter -Name $n.Name | Select-Object -ExpandProperty Status",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            stdout = (result.stdout or "").strip()
            stderr = (result.stderr or "").strip()
            if result.returncode != 0:
                reason = stderr or stdout or "Windows denied access to disable the Bluetooth adapter."
                if "Access is denied" in reason or "Access denied" in reason or "System Error 5" in reason:
                    return ToolResult(
                        success=False,
                        message="Windows blocked the Bluetooth disable operation because the session does not have permission. Please run JARVIS as Administrator or enable Bluetooth manually.",
                        data={"status": "UNKNOWN", "windows_error": reason},
                        error="AccessDeniedBluetoothDisable",
                    )
                return ToolResult(success=False, message=f"Bluetooth could not be disabled: {reason}", data={"status": "UNKNOWN"}, error=reason)
            status = self._normalize_status(stdout)
            if status == "OFF":
                return ToolResult(success=True, message="Bluetooth state = OFF", data={"status": "OFF", "verified": True}, verified=True)
            return ToolResult(success=False, message=f"Bluetooth disable request returned status '{stdout or 'UNKNOWN'}'.", data={"status": status}, error="BluetoothDisableFailed")
        except Exception as e:
            logger.error(f"Bluetooth disable failed: {e}", exc_info=True)
            return ToolResult(success=False, message=f"Bluetooth could not be disabled: {str(e)}", data={"status": "UNKNOWN"}, error=str(e))

    @staticmethod
    def _normalize_status(value: str) -> str:
        val = (value or "").strip().lower()
        if val in {"up", "connected"}:
            return "ON"
        if val in {"down", "disconnected", "disabled", "not present", "notpresent"}:
            return "OFF"
        return val.upper() if val else "UNKNOWN"
