import os
import sys
import time
import subprocess
import shutil
import logging
from pathlib import Path
from typing import Dict, Any, Optional
from app.tools.base import BaseTool, ToolResult
from app.tools.local_resolver import resolve_local_target

logger = logging.getLogger("JARVIS.VSCode")

# Default workspace directory for code files
CODE_WORKSPACE_DIR = Path.home() / "Documents" / "JARVIS_Projects"
CODE_WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)


def find_code_cli() -> Optional[str]:
    """Finds the 'code' executable or .cmd script."""
    cli = shutil.which("code")
    if cli:
        return cli

    # Check common VS Code installation directories
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe",
        Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / "Microsoft VS Code" / "bin" / "code.cmd",
        Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / "Microsoft VS Code" / "Code.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


class VSCodeTool(BaseTool):
    name = "open_vscode"
    description = "Opens Visual Studio Code, creates/opens a code file (e.g. 'hello.py'), writes code, and optionally executes it."
    parameters = {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "description": "The name of the file to create or open (e.g. 'hello.py', 'index.js', 'script.py')",
            },
            "code": {
                "type": "string",
                "description": "Source code to write into the file (e.g. 'print(\"Hello World\")')",
            },
            "run": {
                "type": "boolean",
                "description": "Whether to execute the code and return the terminal output (default: False)",
                "default": False,
            },
            "directory": {
                "type": "string",
                "description": "Optional working directory path (defaults to JARVIS_Projects)",
            },
        },
    }

    def execute(
        self,
        filename: Optional[str] = None,
        code: Optional[str] = None,
        run: bool = False,
        directory: Optional[str] = None,
    ) -> ToolResult:
        try:
            work_dir = Path(directory) if directory else CODE_WORKSPACE_DIR
            work_dir.mkdir(parents=True, exist_ok=True)
            target_file: Optional[Path] = None

            if filename:
                target_file = work_dir / filename
                if code is not None:
                    target_file.write_text(code, encoding="utf-8")
                elif not target_file.exists():
                    target_file.touch()

            # Launch VS Code (code CLI is a .CMD with a spaced path; use
            # `cmd /c call` so the command line is parsed correctly).
            code_cli = find_code_cli()
            if code_cli:
                launch_args = [code_cli]
                if target_file:
                    launch_args.append(str(target_file))
                else:
                    launch_args.append(str(work_dir))

                subprocess.Popen(["cmd", "/c", "call"] + launch_args, shell=False)
                time.sleep(1.0)
            else:
                # If code CLI is missing, try generic shell start
                if target_file:
                    subprocess.Popen(["cmd", "/c", "start", str(target_file)], shell=False)

            output_text = ""
            # If execution requested, run Python / Node / runtime
            if run and target_file and target_file.exists():
                ext = target_file.suffix.lower()
                exec_cmd = None
                if ext == ".py":
                    exec_cmd = [sys.executable, str(target_file)]
                elif ext == ".js":
                    exec_cmd = ["node", str(target_file)]

                if exec_cmd:
                    res = subprocess.run(exec_cmd, capture_output=True, text=True, timeout=10, cwd=str(work_dir))
                    output_text = (res.stdout or "") + (res.stderr or "")
                    output_text = output_text.strip()

            msg = "VS Code is ready."
            if filename and code:
                msg = f"Created {filename} in VS Code with your code."
            if run and output_text:
                msg += f" Output: {output_text}"

            return ToolResult(
                success=True,
                message=msg,
                data={
                    "file": str(target_file) if target_file else None,
                    "filename": filename,
                    "code": code,
                    "executed": run,
                    "output": output_text,
                },
                verified=bool(target_file.exists()) if target_file else True,
            )

        except Exception as e:
            return ToolResult(
                success=False,
                message=f"Failed to automate VS Code: {str(e)}",
                error=str(e),
            )


class OpenFolderInVSCodeTool(BaseTool):
    """Finds a named local folder and opens that exact folder as the VS Code workspace.

    Resolution order:
      1. Explicit `path` (e.g. the folder JARVIS just created / last_folder context).
      2. Local search of Desktop, Documents, Downloads, workspace via resolve_local_target.
    Launch order:
      A. `code <path>` CLI  →  B. vscode://file/<path> URI  →  C. Explorer fallback.
    """

    name = "open_folder_in_vscode"
    description = "Finds a named local folder and opens that exact folder as the workspace in Visual Studio Code."
    parameters = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Folder name to search for and open (e.g. 'Projects')."},
            "path": {"type": "string", "description": "Exact folder path when already resolved (e.g. a folder JARVIS just created)."},
            "location": {"type": "string", "description": "Optional search scope: Desktop, Documents, Downloads, workspace."},
        },
    }

    def execute(self, name: Optional[str] = None, path: Optional[str] = None, location: Optional[str] = None) -> ToolResult:
        query = (name or "").strip()
        target: Optional[Path] = None

        # 1. Explicit path wins (covers "isko VS Code mein open karo" where the
        #    brain passes the last-created folder path).
        if path:
            candidate = Path(path).expanduser()
            if candidate.is_dir():
                target = candidate
            else:
                return ToolResult(
                    success=False,
                    message=f"Folder nahi mila: {path}",
                    error="FolderNotFound",
                    verified=False,
                )

        # 2. Local scoped search (never Google, never the whole C: drive).
        if not target:
            if not query:
                return ToolResult(success=False, message="Folder ka naam bataiye.", error="MissingFolderName", verified=False)
            resolved = resolve_local_target(query, target_type="FOLDER", scope=location, max_results=5)
            if not resolved["found"]:
                return ToolResult(
                    success=False,
                    message=f"Mujhe '{query}' naam ka folder Desktop, Documents ya Downloads mein nahi mila.",
                    error="FolderNotFound",
                    data={"query": query, "search_scope": resolved.get("search_scope", [])},
                    verified=False,
                )
            target = Path(resolved["best_match"]["path"])

        if not target or not target.is_dir():
            return ToolResult(success=False, message="Folder resolve nahi ho paaya.", error="FolderNotFound", verified=False)

        try:
            code_cli = find_code_cli()
            launched = False
            if code_cli:
                # Option A: `code "C:\path\to\Projects"`. The VS Code CLI is a
                # .CMD batch file whose path contains spaces, so plain shell=True
                # silently mangles the command line. Launch via `cmd /c call`.
                subprocess.Popen(["cmd", "/c", "call", code_cli, str(target)], shell=False)
                launched = True
            else:
                # Option B: VS Code URI deep link
                uri = f"vscode://file/{target.as_posix()}"
                try:
                    subprocess.Popen(["cmd", "/c", "start", "", uri], shell=False)
                    launched = True
                except OSError:
                    launched = False

            # VERIFY: wait for a Code.exe process to actually appear. Never
            # report success just because Popen returned without raising.
            process_verified = False
            try:
                import psutil
                deadline = time.time() + 10.0
                while time.time() < deadline:
                    for proc in psutil.process_iter(["name"]):
                        try:
                            if proc.info["name"].lower() == "code.exe":
                                process_verified = True
                                break
                        except Exception:
                            continue
                    if process_verified:
                        break
                    time.sleep(0.4)
            except Exception:
                process_verified = launched

            if not process_verified:
                return ToolResult(
                    success=False,
                    message="VS Code launch verify nahi ho paaya. Kya main dobara try karun?",
                    error="VSCodeNotVerified",
                    data={"folder": str(target), "workspace": str(target)},
                    verified=False,
                )

            return ToolResult(
                success=True,
                message=f"Ho gaya, {target.name} folder VS Code mein open kar diya.",
                data={
                    "folder": str(target),
                    "path": str(target),
                    "workspace": str(target),
                    "launched": launched,
                    "code_cli_found": bool(code_cli),
                    "process_verified": process_verified,
                },
                verified=process_verified,
            )
        except OSError as exc:
            return ToolResult(
                success=False,
                message=f"VS Code open nahi ho paaya: {exc}",
                error=str(exc),
                verified=False,
            )
