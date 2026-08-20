import time
import subprocess
import os
import logging
from typing import Dict, Any, Optional, List
from pathlib import Path
from app.tools.base import BaseTool, ToolResult
from app.config import SCREENSHOTS_DIR

logger = logging.getLogger("JARVIS.WindowsTools")

try:
    import pyautogui
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None

try:
    import pygetwindow as gw
except ImportError:
    gw = None


class FocusWindowTool(BaseTool):
    name = "focus_window"
    description = "Focuses and brings a window to the foreground by its window title or application name."
    parameters = {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "Window title or process name to focus (e.g. 'WhatsApp', 'Notepad', 'Visual Studio Code')",
            }
        },
        "required": ["title"],
    }

    def execute(self, title: str) -> ToolResult:
        try:
            if not gw:
                import pygetwindow as gw
            windows = gw.getWindowsWithTitle(title)
            if not windows:
                all_titles = gw.getAllTitles()
                matched = [t for t in all_titles if title.lower() in t.lower() and t.strip()]
                if matched:
                    windows = gw.getWindowsWithTitle(matched[0])

            if windows:
                win = windows[0]
                if win.isMinimized:
                    win.restore()
                win.activate()
                time.sleep(0.3)
                return ToolResult(
                    success=True,
                    message=f"Focused window '{win.title}'.",
                    data={"title": win.title},
                    verified=True,
                )
            return ToolResult(
                success=False,
                message=f"No window found matching '{title}'.",
                error="WindowNotFound",
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Could not focus window: {str(e)}",
                error=str(e),
            )


class ScreenshotTool(BaseTool):
    name = "screenshot"
    description = "Takes a screenshot of the current Windows desktop screen and saves it to disk."
    parameters = {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "description": "Optional filename for the screenshot (e.g. 'desktop_capture.png')",
            }
        },
    }

    def execute(self, filename: Optional[str] = None) -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            ts = int(time.time())
            name = filename or f"screenshot_{ts}.png"
            if not name.endswith(".png"):
                name += ".png"
            filepath = SCREENSHOTS_DIR / name
            pyautogui.screenshot(str(filepath))

            if filepath.exists() and filepath.stat().st_size > 0:
                return ToolResult(
                    success=True,
                    message="Screenshot captured successfully.",
                    data={"filepath": str(filepath), "filename": name},
                    verified=True,
                )
            return ToolResult(
                success=False,
                message="Screenshot file was not saved.",
                error="FileSaveFailed",
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to capture screenshot: {str(e)}",
                error=str(e),
            )


class TakeScreenshotTool(ScreenshotTool):
    """Alias for backwards compatibility."""
    name = "take_screenshot"


class KeyboardActionTool(BaseTool):
    name = "type_text"
    description = "Types text directly into the currently active or focused window."
    parameters = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "The text to type"},
            "press_enter": {"type": "boolean", "description": "Whether to press Enter after typing"},
        },
        "required": ["text"],
    }

    def execute(self, text: str, press_enter: bool = False) -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            pyautogui.write(text, interval=0.01)
            if press_enter:
                pyautogui.press("enter")
            return ToolResult(
                success=True,
                message=f"Typed text into active window.",
                data={"text_length": len(text)},
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to type text: {str(e)}",
                error=str(e),
            )


class KeyPressTool(BaseTool):
    name = "keypress"
    description = "Presses a single key on the keyboard (e.g. 'enter', 'tab', 'esc', 'space', 'backspace', 'up', 'down')."
    parameters = {
        "type": "object",
        "properties": {
            "key": {
                "type": "string",
                "description": "Key name to press (e.g. 'enter', 'escape', 'tab', 'space', 'win')",
            },
            "presses": {
                "type": "integer",
                "description": "Number of times to press the key (default: 1)",
                "default": 1,
            },
        },
        "required": ["key"],
    }

    def execute(self, key: str, presses: int = 1) -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            pyautogui.press(key.lower().strip(), presses=presses, interval=0.05)
            return ToolResult(
                success=True,
                message=f"Pressed key '{key}'.",
                data={"key": key, "presses": presses},
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to press key {key}: {str(e)}",
                error=str(e),
            )


class HotkeyTool(BaseTool):
    name = "hotkey"
    description = "Presses a combination of keys simultaneously (e.g. ['ctrl', 's'], ['alt', 'f4'], ['win', 'd'], ['ctrl', 'shift', 'esc'])."
    parameters = {
        "type": "object",
        "properties": {
            "keys": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of keys to press together (e.g. ['ctrl', 'c'])",
            }
        },
        "required": ["keys"],
    }

    def execute(self, keys: List[str]) -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            clean_keys = [k.lower().strip() for k in keys]
            pyautogui.hotkey(*clean_keys)
            return ToolResult(
                success=True,
                message=f"Pressed hotkey: {'+'.join(clean_keys)}",
                data={"keys": clean_keys},
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to press hotkey: {str(e)}",
                error=str(e),
            )


class PressHotkeyTool(HotkeyTool):
    """Alias for backwards compatibility."""
    name = "press_hotkey"


class ClickTool(BaseTool):
    name = "click"
    description = "Clicks the mouse at specified screen coordinates (x, y) or at the current mouse cursor location."
    parameters = {
        "type": "object",
        "properties": {
            "x": {
                "type": "integer",
                "description": "Optional X coordinate on screen",
            },
            "y": {
                "type": "integer",
                "description": "Optional Y coordinate on screen",
            },
            "button": {
                "type": "string",
                "enum": ["left", "right", "middle"],
                "description": "Mouse button to click (default: 'left')",
                "default": "left",
            },
        },
    }

    def execute(self, x: Optional[int] = None, y: Optional[int] = None, button: str = "left") -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            if x is not None and y is not None:
                pyautogui.click(x=x, y=y, button=button)
                msg = f"Clicked {button} button at ({x}, {y})."
            else:
                pyautogui.click(button=button)
                msg = f"Clicked {button} button."
            return ToolResult(
                success=True,
                message=msg,
                data={"x": x, "y": y, "button": button},
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Click failed: {str(e)}",
                error=str(e),
            )


class DoubleClickTool(BaseTool):
    name = "double_click"
    description = "Double-clicks the mouse at specified screen coordinates (x, y) or at current cursor location."
    parameters = {
        "type": "object",
        "properties": {
            "x": {
                "type": "integer",
                "description": "Optional X coordinate",
            },
            "y": {
                "type": "integer",
                "description": "Optional Y coordinate",
            },
        },
    }

    def execute(self, x: Optional[int] = None, y: Optional[int] = None) -> ToolResult:
        try:
            if not pyautogui:
                import pyautogui
            if x is not None and y is not None:
                pyautogui.doubleClick(x=x, y=y)
                msg = f"Double clicked at ({x}, {y})."
            else:
                pyautogui.doubleClick()
                msg = "Double clicked."
            return ToolResult(
                success=True,
                message=msg,
                data={"x": x, "y": y},
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Double click failed: {str(e)}",
                error=str(e),
            )


class FindElementTool(BaseTool):
    name = "find_element"
    description = "Finds on-screen windows or UI elements by title/name, returning their bounding box coordinates."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Window title or element text to find",
            }
        },
        "required": ["query"],
    }

    def execute(self, query: str) -> ToolResult:
        try:
            if not gw:
                import pygetwindow as gw
            all_windows = gw.getAllWindows()
            matched = []
            for w in all_windows:
                if query.lower() in w.title.lower() and w.title.strip():
                    matched.append({
                        "title": w.title,
                        "left": w.left,
                        "top": w.top,
                        "width": w.width,
                        "height": w.height,
                        "center_x": w.left + w.width // 2,
                        "center_y": w.top + w.height // 2,
                        "is_active": w.isActive,
                    })

            if matched:
                return ToolResult(
                    success=True,
                    message=f"Found element '{query}' on screen.",
                    data={"matches": matched, "first": matched[0]},
                    verified=True,
                )
            return ToolResult(
                success=False,
                message=f"Could not find on-screen element for '{query}'.",
                error="ElementNotFound",
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Find element failed: {str(e)}",
                error=str(e),
            )


class LockWorkstationTool(BaseTool):
    name = "lock_workstation"
    description = "Locks the Windows workstation/computer screen immediately."
    parameters = {"type": "object", "properties": {}}

    def execute(self) -> ToolResult:
        try:
            import ctypes
            ctypes.windll.user32.LockWorkStation()
            return ToolResult(
                success=True,
                message="Windows workstation locked.",
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to lock workstation: {str(e)}",
                error=str(e),
            )
