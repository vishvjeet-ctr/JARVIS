import os
import time
import subprocess
import shutil
import difflib
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from app.tools.base import BaseTool, ToolResult

logger = logging.getLogger("JARVIS.Apps")

try:
    import psutil
except ImportError:
    psutil = None

try:
    import pygetwindow as gw
except ImportError:
    gw = None

# Known application definitions & execution mappings
KNOWN_APPS: Dict[str, Dict[str, Any]] = {
    "whatsapp": {
        "names": [
            "whatsapp", "whatapp", "what's app", "what sap", "what app",
            "watsapp", "watssap", "wats app", "wa", "whatsappdesktop"
        ],
        "commands": [
            "whatsapp:",
            r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
            ["cmd", "/c", "start", "", "whatsapp:"],
        ],
        "process_names": ["whatsapp", "whatsapp.root"],
        "window_keywords": ["whatsapp"],
        "display_name": "WhatsApp",
    },
    "vscode": {
        "names": ["vscode", "vs code", "visual studio code", "code"],
        "commands": [
            ["code"],
            [str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe")],
            [str(Path(os.environ.get("ProgramFiles", "")) / "Microsoft VS Code" / "Code.exe")],
            ["cmd", "/c", "code"],
        ],
        "process_names": ["code"],
        "window_keywords": ["visual studio code", "code"],
        "display_name": "VS Code",
    },
    "notepad": {
        "names": ["notepad", "text editor", "note pad"],
        "commands": [["notepad.exe"]],
        "process_names": ["notepad"],
        "window_keywords": ["notepad"],
        "display_name": "Notepad",
    },
    "chrome": {
        "names": ["chrome", "google chrome", "google"],
        "commands": [
            ["chrome"],
            [r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
            [r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
            [str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe")],
            ["cmd", "/c", "start", "chrome"],
        ],
        "process_names": ["chrome"],
        "window_keywords": ["chrome", "google chrome"],
        "display_name": "Chrome",
    },
    "edge": {
        "names": ["edge", "microsoft edge", "msedge"],
        "commands": [
            ["msedge"],
            [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
            [r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
            ["cmd", "/c", "start", "msedge"],
        ],
        "process_names": ["msedge"],
        "window_keywords": ["edge", "microsoft edge"],
        "display_name": "Microsoft Edge",
    },
    "calculator": {
        "names": ["calculator", "calc"],
        "commands": [["calc.exe"], ["cmd", "/c", "start", "calculator:"]],
        "process_names": ["calculatorapp", "calculator", "calc"],
        "window_keywords": ["calculator"],
        "display_name": "Calculator",
    },
    "file_explorer": {
        "names": ["file explorer", "explorer", "files", "my computer", "downloads", "documents"],
        "commands": [["explorer.exe"]],
        "process_names": ["explorer"],
        "window_keywords": ["explorer", "file explorer", "this pc"],
        "display_name": "File Explorer",
    },
    "spotify": {
        "names": ["spotify"],
        "commands": [
            ["cmd", "/c", "start", "spotify:"],
            [str(Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe")],
        ],
        "process_names": ["spotify"],
        "window_keywords": ["spotify"],
        "display_name": "Spotify",
    },
    "discord": {
        "names": ["discord"],
        "commands": [
            ["cmd", "/c", "start", "discord:"],
            [str(Path(os.environ.get("LOCALAPPDATA", "")) / "Discord" / "Update.exe"), "--processStart", "Discord.exe"],
        ],
        "process_names": ["discord"],
        "window_keywords": ["discord"],
        "display_name": "Discord",
    },
    "terminal": {
        "names": ["terminal", "powershell", "cmd", "command prompt", "windows terminal"],
        "commands": [["wt.exe"], ["powershell.exe"], ["cmd.exe"]],
        "process_names": ["windowsterminal", "powershell", "cmd"],
        "window_keywords": ["terminal", "powershell", "command prompt"],
        "display_name": "Terminal",
    },
    "paint": {
        "names": ["paint", "mspaint"],
        "commands": [["mspaint.exe"]],
        "process_names": ["mspaint"],
        "window_keywords": ["paint"],
        "display_name": "Paint",
    },
}


def find_installed_executable(app_name: str) -> Optional[str]:
    """Finds binary path in PATH or common directories."""
    # Check PATH
    cmd = shutil.which(app_name)
    if cmd:
        return cmd

    # Check common Start Menu & Program Files locations
    search_dirs = [
        Path(os.environ.get("ProgramFiles", "C:\\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    ]
    for root_dir in search_dirs:
        if root_dir.exists():
            for match in root_dir.glob(f"**/{app_name}.exe"):
                return str(match)
    return None


def verify_application_running(process_names: List[str], window_keywords: List[str], max_wait: float = 3.0) -> bool:
    """Verifies that an application process or window is active."""
    start_time = time.time()
    while time.time() - start_time < max_wait:
        # Check window titles
        try:
            if not gw:
                import pygetwindow as gw_mod
            else:
                gw_mod = gw
            titles = gw_mod.getAllTitles()
            for title in titles:
                t_lower = title.lower()
                if any(kw in t_lower for kw in window_keywords) and title.strip():
                    return True
        except Exception:
            pass

        # Check process list
        if psutil:
            try:
                for proc in psutil.process_iter(["name"]):
                    pname = (proc.info.get("name") or "").lower()
                    if any(target in pname for target in process_names):
                        return True
            except Exception:
                pass

        time.sleep(0.3)
    return False


class OpenApplicationTool(BaseTool):
    name = "open_application"
    description = "Opens a Windows application by name (e.g. 'Google Chrome', 'WhatsApp', 'VS Code', 'Notepad', 'Calculator', 'File Explorer')."
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Name of the application to open (e.g. 'Chrome', 'WhatsApp', 'VS Code', 'Notepad')",
            },
            "args": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional command line arguments to pass to the application",
            },
        },
        "required": ["name"],
    }

    def execute(self, name: str, args: Optional[List[str]] = None) -> ToolResult:
        query = name.lower().strip()
        extra_args = args or []

        # 1. Match known application registry directly or via aliases
        app_entry = None
        for key, entry in KNOWN_APPS.items():
            if query in entry["names"] or any(n in query for n in entry["names"]):
                app_entry = entry
                break

        # 1b. Fuzzy match
        if not app_entry:
            all_names_map = {}
            for key, entry in KNOWN_APPS.items():
                for alias in entry["names"]:
                    all_names_map[alias] = entry

            close_matches = difflib.get_close_matches(query, list(all_names_map.keys()), n=1, cutoff=0.65)
            if close_matches:
                app_entry = all_names_map[close_matches[0]]

        if app_entry:
            display_name = app_entry["display_name"]
            procs = app_entry.get("process_names", [query])
            win_kws = app_entry.get("window_keywords", [query])

            # Try commands in order
            for cmd_candidate in app_entry["commands"]:
                try:
                    if isinstance(cmd_candidate, str):
                        # Protocol or shell command
                        if hasattr(os, "startfile"):
                            os.startfile(cmd_candidate)
                        else:
                            subprocess.Popen(["cmd", "/c", "start", "", cmd_candidate] + extra_args, shell=False)
                    else:
                        full_cmd = list(cmd_candidate) + extra_args
                        if Path(full_cmd[0]).is_absolute() and not Path(full_cmd[0]).exists():
                            continue
                        subprocess.Popen(full_cmd, shell=False)

                    # Step 4: Verify application window / process exists
                    time.sleep(0.5)
                    verified = verify_application_running(procs, win_kws, max_wait=3.0)

                    return ToolResult(
                        success=True,
                        message=f"{display_name} is open.",
                        data={"app": display_name, "verified": verified},
                        verified=verified,
                    )
                except Exception as e:
                    logger.debug(f"Candidate '{cmd_candidate}' failed: {e}")
                    continue

        # 2. Generic fallback - Try finding executable in PATH or Program Files
        custom_path = find_installed_executable(query)
        if custom_path:
            try:
                subprocess.Popen([custom_path] + extra_args)
                time.sleep(0.5)
                verified = verify_application_running([query], [query], max_wait=3.0)
                return ToolResult(
                    success=True,
                    message=f"{name.capitalize()} is open.",
                    data={"app": name, "path": custom_path, "verified": verified},
                    verified=verified,
                )
            except Exception as e:
                return ToolResult(
                    success=False,
                    message=f"Failed to launch {name}: {str(e)}",
                    error=str(e),
                )

        # 3. Try Windows startfile protocol
        if hasattr(os, "startfile"):
            try:
                os.startfile(query)
                time.sleep(0.5)
                verified = verify_application_running([query], [query], max_wait=2.5)
                return ToolResult(
                    success=True,
                    message=f"{name.capitalize()} is open.",
                    data={"app": name, "verified": verified},
                    verified=verified,
                )
            except Exception:
                pass

        return ToolResult(
            success=False,
            message=f"I couldn't find {name} on this computer.",
            error="ApplicationNotFound",
        )


class CloseApplicationTool(BaseTool):
    name = "close_application"
    description = "Closes a running Windows application by name or window title."
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Name of the application to close (e.g. 'Chrome', 'Notepad', 'VS Code')",
            }
        },
        "required": ["name"],
    }

    def execute(self, name: str) -> ToolResult:
        query = name.lower().strip()
        closed_count = 0

        # Match known apps process names
        target_procs = []
        for key, entry in KNOWN_APPS.items():
            if query in entry["names"] or any(n in query for n in entry["names"]):
                target_procs = entry["process_names"]
                break

        if not target_procs:
            target_procs = [query]

        try:
            if psutil:
                for proc in psutil.process_iter(["pid", "name"]):
                    try:
                        pname = proc.info["name"].lower()
                        if any(target in pname for target in target_procs):
                            proc.terminate()
                            closed_count += 1
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
            else:
                for target in target_procs:
                    subprocess.run(["taskkill", "/F", "/IM", f"{target}.exe"], capture_output=True)
                    closed_count += 1

            if closed_count > 0:
                return ToolResult(
                    success=True,
                    message=f"Closed {name.capitalize()}.",
                    data={"closed_instances": closed_count},
                    verified=True,
                )
            return ToolResult(
                success=True,
                message=f"{name.capitalize()} is not currently running.",
                verified=True,
            )
        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Could not close {name}: {str(e)}",
                error=str(e),
            )
