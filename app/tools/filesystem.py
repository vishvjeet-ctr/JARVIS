"""Verified, location-aware filesystem tools for natural JARVIS commands."""

import difflib
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from app.config import config
from app.tools.base import BaseTool, ToolResult

logger = logging.getLogger("JARVIS.Filesystem")
DEBUG = os.getenv("DEBUG", "false").lower() == "true"


def _folder_from_candidates(name: str) -> Path:
    """Use redirected OneDrive folders on Windows when they are present."""
    home = Path.home()
    candidates = []
    one_drive = os.getenv("OneDrive") or os.getenv("OneDriveConsumer")
    if one_drive:
        candidates.append(Path(one_drive) / name)
    candidates.extend([home / name, Path(os.getenv("USERPROFILE", str(home))) / name])
    return next((candidate for candidate in candidates if candidate.exists()), candidates[0])


USER_DOCUMENTS = _folder_from_candidates("Documents")
USER_DOWNLOADS = _folder_from_candidates("Downloads")
USER_DESKTOP = _folder_from_candidates("Desktop")

_LOCATION_ALIASES = {
    "desktop": USER_DESKTOP,
    "documents": USER_DOCUMENTS,
    "document": USER_DOCUMENTS,
    "downloads": USER_DOWNLOADS,
    "download": USER_DOWNLOADS,
    "workspace": Path.cwd(),
    "current": Path.cwd(),
}


def _normalise(value: str) -> str:
    return " ".join((value or "").casefold().replace("_", " ").split())


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except (ValueError, OSError):
        return False


def known_locations() -> Dict[str, Path]:
    """Return the small, private default search scope used by JARVIS."""
    return {
        "Desktop": USER_DESKTOP,
        "Documents": USER_DOCUMENTS,
        "Downloads": USER_DOWNLOADS,
        "Workspace": Path.cwd(),
    }


def is_safe_user_path(path: Path) -> bool:
    """Prevent broad/system paths from being changed by a spoken command."""
    candidate = path.expanduser()
    safe_roots = list(known_locations().values()) + [Path(tempfile.gettempdir())]
    return any(_is_relative_to(candidate, root) for root in safe_roots)


def resolve_location(location: Optional[str], current_location: Optional[str] = None) -> Optional[Path]:
    """Resolve a spoken location without accepting arbitrary system roots."""
    if current_location and not location:
        current = Path(current_location)
        if current.exists() and current.is_dir() and is_safe_user_path(current):
            return current
    raw = (location or config.default_folder_location or "Desktop").strip()
    normalized = _normalise(raw)
    for alias, path in _LOCATION_ALIASES.items():
        if alias == normalized or alias in normalized.split():
            return path
    candidate = Path(raw).expanduser()
    if candidate.is_absolute() and is_safe_user_path(candidate):
        return candidate
    return None


def location_label(path: Path) -> str:
    candidate = path.resolve(strict=False)
    for label, root in known_locations().items():
        if _is_relative_to(candidate, root):
            relative = candidate.relative_to(root.resolve(strict=False))
            return label if str(relative) == "." else f"{label}/{relative}"
    return str(path)


def _match_score(query: str, path: Path, is_file: bool) -> float:
    wanted = _normalise(query)
    name = _normalise(path.name)
    stem = _normalise(path.stem) if is_file else name
    suffix = _normalise(path.suffix.lstrip(".")) if is_file else ""
    if wanted in {name, stem, suffix}:
        return 1.0
    if name.startswith(wanted) or stem.startswith(wanted):
        return 0.90
    wanted_tokens = set(wanted.split())
    name_tokens = set(name.replace(".", " ").split())
    if wanted_tokens and wanted_tokens.issubset(name_tokens):
        return 0.82
    return difflib.SequenceMatcher(None, wanted, stem).ratio()


def _search_roots(scope: Optional[Iterable[str] | str], current_location: Optional[str] = None) -> List[Path]:
    if scope is None:
        roots = list(known_locations().values())[:3]
        if current_location:
            current = resolve_location(current_location)
            if current:
                roots.insert(0, current)
    elif isinstance(scope, str):
        resolved = resolve_location(scope, current_location)
        roots = [resolved] if resolved else []
    else:
        roots = [resolve_location(value, current_location) for value in scope]
    unique = []
    for root in roots:
        if root and root.exists() and root.is_dir() and root not in unique:
            unique.append(root)
    return unique


def _find_by_name(
    name: str,
    *,
    want_file: bool,
    scope: Optional[Iterable[str] | str] = None,
    current_location: Optional[str] = None,
    max_results: int = 5,
) -> List[Dict[str, Any]]:
    """Bounded fuzzy search in Desktop, Documents and Downloads only."""
    query = (name or "").strip()
    if not query:
        return []
    deadline = time.monotonic() + max(1.0, config.filesystem_search_timeout)
    matches: List[Dict[str, Any]] = []
    seen = set()
    for root in _search_roots(scope, current_location):
        try:
            for current, directories, files in os.walk(root, topdown=True, onerror=lambda _error: None):
                directories[:] = [entry for entry in directories if not entry.startswith((".", "$"))]
                entries = files if want_file else directories
                for entry in entries:
                    if time.monotonic() >= deadline:
                        break
                    path = Path(current) / entry
                    score = _match_score(query, path, want_file)
                    if score < 0.72:
                        continue
                    key = str(path.resolve(strict=False)).casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    payload: Dict[str, Any] = {
                        "name": path.name,
                        "path": str(path),
                        "location": location_label(path),
                        "score": round(score, 3),
                        "type": "FILE" if want_file else "FOLDER",
                    }
                    if want_file:
                        try:
                            payload["size_bytes"] = path.stat().st_size
                        except OSError:
                            payload["size_bytes"] = None
                    else:
                        try:
                            payload["is_empty"] = not any(path.iterdir())
                        except OSError:
                            payload["is_empty"] = False
                    matches.append(payload)
                if time.monotonic() >= deadline:
                    break
        except OSError:
            continue
    matches.sort(key=lambda item: (-item["score"], item["location"].casefold()))
    return matches[: max(1, min(int(max_results), 5))]


def find_folders_by_name(name: str, scope: Optional[Iterable[str] | str] = None, current_location: Optional[str] = None, max_results: int = 5) -> List[Dict[str, Any]]:
    return _find_by_name(name, want_file=False, scope=scope, current_location=current_location, max_results=max_results)


def find_files_by_name(name: str, scope: Optional[Iterable[str] | str] = None, current_location: Optional[str] = None, max_results: int = 5) -> List[Dict[str, Any]]:
    return _find_by_name(name, want_file=True, scope=scope, current_location=current_location, max_results=max_results)


def _safe_existing_path(raw_path: str, *, want_file: Optional[bool] = None) -> Optional[Path]:
    path = Path(raw_path).expanduser()
    if not path.exists() or not is_safe_user_path(path):
        return None
    if want_file is True and not path.is_file():
        return None
    if want_file is False and not path.is_dir():
        return None
    return path


class _FilesystemTool(BaseTool):
    """Shared helpers so every tool returns a verified, structured result."""

    @staticmethod
    def _result(success: bool, message: str, *, error: Optional[str] = None, **data: Any) -> ToolResult:
        if DEBUG:
            logger.debug("[FILESYSTEM] success=%s error=%s path=%s message=%s", success, error, data.get("path") or data.get("deleted"), message)
        return ToolResult(success=success, message=message, error=error, data=data, verified=success)


class FindFileTool(_FilesystemTool):
    name = "find_file"
    description = "Finds files by exact, partial, or fuzzy name in a scoped set of user folders."
    parameters = {"type": "object", "properties": {"filename": {"type": "string"}, "search_dir": {"type": "string"}, "max_results": {"type": "integer", "default": 5}}, "required": ["filename"]}

    def execute(self, filename: str, search_dir: Optional[str] = None, max_results: int = 5) -> ToolResult:
        matches = find_files_by_name(filename, scope=search_dir, max_results=max_results)
        if not matches:
            return self._result(False, f"Mujhe {filename} naam ki file nahi mili.", error="FileNotFound", files=[])
        return self._result(True, f"{len(matches)} matching file mili hain.", files=matches)


class FindFolderTool(_FilesystemTool):
    name = "find_folder"
    description = "Finds folders by exact, partial, or fuzzy name in Desktop, Documents, Downloads, or one supplied location."
    parameters = {"type": "object", "properties": {"name": {"type": "string"}, "location": {"type": "string"}, "max_results": {"type": "integer", "default": 5}}, "required": ["name"]}

    def execute(self, name: str, location: Optional[str] = None, max_results: int = 5) -> ToolResult:
        matches = find_folders_by_name(name, scope=location, max_results=max_results)
        if not matches:
            return self._result(False, f"Mujhe {name} naam ka folder nahi mila.", error="FolderNotFound", folders=[])
        return self._result(True, f"{len(matches)} matching folder mile hain.", folders=matches)


class CreateFileTool(_FilesystemTool):
    name = "create_file"
    description = "Creates a text file in a chosen safe user folder, then verifies it exists."
    parameters = {"type": "object", "properties": {"filepath": {"type": "string"}, "content": {"type": "string", "default": ""}, "location": {"type": "string"}}, "required": ["filepath"]}

    def execute(self, filepath: str, content: str = "", location: Optional[str] = None) -> ToolResult:
        raw = Path(filepath)
        target = raw if raw.is_absolute() else (resolve_location(location) or USER_DOCUMENTS) / raw
        if not is_safe_user_path(target):
            return self._result(False, "Ye file location safe user folders ke bahar hai.", error="UnsafePath")
        if target.exists():
            return self._result(False, f"{target.name} pehle se exist karti hai.", error="AlreadyExists", path=str(target))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return self._result(target.is_file(), f"{target.name} file bana di.", path=str(target), size=len(content))
        except OSError as exc:
            return self._result(False, f"File create nahi ho paayi: {exc}", error="CreateFailed")


class WriteFileTool(_FilesystemTool):
    name = "write_file"
    description = "Writes or appends text to an existing safe file."
    parameters = {"type": "object", "properties": {"filepath": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean", "default": False}}, "required": ["filepath", "content"]}

    def execute(self, filepath: str, content: str, append: bool = False) -> ToolResult:
        raw = Path(filepath).expanduser()
        if not is_safe_user_path(raw):
            return self._result(False, "File nahi mili ya safe location mein nahi hai.", error="UnsafePath")
        if raw.exists() and raw.is_dir():
            return self._result(False, "Target path ek folder hai, file nahi.", error="IsADirectory")
        try:
            raw.parent.mkdir(parents=True, exist_ok=True)
            with raw.open("a" if append else "w", encoding="utf-8") as handle:
                handle.write(content)
            return self._result(raw.is_file(), f"{raw.name} update kar di.", path=str(raw), size=len(content), appended=append)
        except OSError as exc:
            return self._result(False, f"File write nahi ho paayi: {exc}", error="WriteFailed")


class ReadFileTool(_FilesystemTool):
    name = "read_file"
    description = "Reads a local text file from an explicit safe path."
    parameters = {"type": "object", "properties": {"filepath": {"type": "string"}, "max_lines": {"type": "integer", "default": 50}}, "required": ["filepath"]}

    def execute(self, filepath: str, max_lines: int = 50) -> ToolResult:
        target = _safe_existing_path(filepath, want_file=True)
        if not target:
            return self._result(False, "File nahi mili.", error="FileNotFound")
        try:
            with target.open("r", encoding="utf-8", errors="replace") as handle:
                content = "".join(handle.readline() for _ in range(max(1, min(max_lines, 200))))
            return self._result(True, f"{target.name} read kar li.", path=str(target), content=content)
        except OSError as exc:
            return self._result(False, f"File read nahi ho paayi: {exc}", error="ReadFailed")


class CreateFolderTool(_FilesystemTool):
    name = "create_folder"
    description = "Creates a named folder in Desktop, Documents, Downloads, or the configured default location and verifies it exists."
    parameters = {"type": "object", "properties": {"name": {"type": "string"}, "location": {"type": "string"}, "folderpath": {"type": "string"}, "unique": {"type": "boolean", "default": False, "description": "Pick a safe unique name like 'Projects (2)' if the name already exists."}}, "anyOf": [{"required": ["name"]}, {"required": ["folderpath"]}]}

    def execute(self, name: Optional[str] = None, location: Optional[str] = None, folderpath: Optional[str] = None, unique: bool = False) -> ToolResult:
        raw = (name or folderpath or "").strip()
        supplied = Path(raw)
        base = resolve_location(location)
        target = supplied if supplied.is_absolute() else (base or USER_DESKTOP) / supplied
        if not raw or supplied.name in {"", ".", ".."} or not is_safe_user_path(target):
            return self._result(False, "Folder ka naam ya location valid nahi hai.", error="InvalidPath")
        if target.exists():
            if unique:
                # e.g. "Projects" exists → try "Projects (2)", "Projects (3)", ...
                base_name = target.name
                counter = 2
                while True:
                    candidate = target.with_name(f"{base_name} ({counter})")
                    if not candidate.exists():
                        target = candidate
                        break
                    counter += 1
            else:
                return self._result(False, f"{target.name} folder already exist karta hai. Kya aap kisi doosre naam se banana chahte hain?", error="AlreadyExists", path=str(target), location=location_label(target))
        try:
            target.mkdir(parents=True, exist_ok=False)
            return self._result(target.is_dir(), f"Ho gaya, {target.name} folder bana diya.", path=str(target), location=location_label(target))
        except OSError as exc:
            return self._result(False, f"Folder create nahi ho paaya: {exc}", error="CreateFailed")


class DeleteFileTool(_FilesystemTool):
    name = "delete_file"
    description = "Permanently deletes an explicitly resolved file. Requires explicit confirmed task state."
    is_dangerous = True
    parameters = {"type": "object", "properties": {"filepath": {"type": "string"}, "path": {"type": "string"}}, "anyOf": [{"required": ["filepath"]}, {"required": ["path"]}]}

    def execute(self, filepath: Optional[str] = None, path: Optional[str] = None) -> ToolResult:
        raw = filepath or path or ""
        target = _safe_existing_path(raw, want_file=True)
        if not target:
            return self._result(False, "File nahi mili ya safe location mein nahi hai.", error="FileNotFound")
        try:
            target.unlink()
        except OSError:
            # OneDrive / antivirus filters can transiently reject unlink(); the
            # shell builtin usually still works.
            if os.name == "nt":
                try:
                    subprocess.run(["cmd", "/c", "del", "/f", "/q", str(target)], check=False, capture_output=True)
                except OSError:
                    pass
        return self._result(not target.exists(), f"Ho gaya, {target.name} file delete kar di.", deleted=str(target), path=str(target)) if not target.exists() else self._result(False, "File delete nahi ho paayi. Aap chahein to dobara try kar sakte hain.", error="DeleteFailed")


class DeleteFolderTool(_FilesystemTool):
    name = "delete_folder"
    description = "Permanently deletes an explicitly resolved folder. Requires explicit confirmed task state for non-empty folders."
    is_dangerous = True
    parameters = {"type": "object", "properties": {"path": {"type": "string"}, "filepath": {"type": "string"}}, "anyOf": [{"required": ["path"]}, {"required": ["filepath"]}]}

    def execute(self, path: Optional[str] = None, filepath: Optional[str] = None) -> ToolResult:
        raw = path or filepath or ""
        target = _safe_existing_path(raw, want_file=False)
        roots = [root.resolve(strict=False) for root in known_locations().values()]
        if not target or target.resolve(strict=False) in roots:
            return self._result(False, "Folder nahi mila ya delete karna safe nahi hai.", error="FolderNotFound")
        try:
            shutil.rmtree(target)
        except OSError:
            # OneDrive / antivirus filters can transiently reject rmtree(); the
            # shell builtin usually still works.
            if os.name == "nt":
                try:
                    subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(target)], check=False, capture_output=True)
                except OSError:
                    pass
        return self._result(not target.exists(), f"Ho gaya, {target.name} folder delete kar diya.", deleted=str(target), path=str(target)) if not target.exists() else self._result(False, "Folder delete nahi ho paaya. Aap chahein to dobara try kar sakte hain.", error="DeleteFailed")


class RenameFileTool(_FilesystemTool):
    name = "rename_file"
    description = "Renames a resolved file and verifies the new file exists."
    parameters = {"type": "object", "properties": {"path": {"type": "string"}, "new_name": {"type": "string"}}, "required": ["path", "new_name"]}

    def execute(self, path: str, new_name: str) -> ToolResult:
        source = _safe_existing_path(path, want_file=True)
        if not source or not new_name.strip():
            return self._result(False, "File ya naya naam valid nahi hai.", error="FileNotFound")
        final_name = Path(new_name.strip()).name
        if not Path(final_name).suffix:
            final_name += source.suffix
        destination = source.with_name(final_name)
        if destination.exists():
            return self._result(False, f"{destination.name} pehle se exist karti hai.", error="AlreadyExists", path=str(destination))
        try:
            source.rename(destination)
            return self._result(destination.is_file() and not source.exists(), f"Ho gaya, file ka naam {destination.name} kar diya.", path=str(destination), source=str(source))
        except OSError as exc:
            return self._result(False, f"File rename nahi ho paayi: {exc}", error="RenameFailed")


class RenameFolderTool(_FilesystemTool):
    name = "rename_folder"
    description = "Renames a resolved folder and verifies the new folder exists."
    parameters = {"type": "object", "properties": {"path": {"type": "string"}, "new_name": {"type": "string"}}, "required": ["path", "new_name"]}

    def execute(self, path: str, new_name: str) -> ToolResult:
        source = _safe_existing_path(path, want_file=False)
        if not source or not new_name.strip():
            return self._result(False, "Folder ya naya naam valid nahi hai.", error="FolderNotFound")
        destination = source.with_name(Path(new_name.strip()).name)
        if destination.exists():
            return self._result(False, f"{destination.name} folder already exist karta hai.", error="AlreadyExists", path=str(destination))
        try:
            source.rename(destination)
            return self._result(destination.is_dir() and not source.exists(), f"Ho gaya, folder ka naam {destination.name} kar diya.", path=str(destination), source=str(source))
        except OSError as exc:
            return self._result(False, f"Folder rename nahi ho paaya: {exc}", error="RenameFailed")


class _TransferTool(_FilesystemTool):
    target_is_file = False
    move = False

    def _transfer(self, path: str, destination: str) -> ToolResult:
        source = _safe_existing_path(path, want_file=self.target_is_file)
        target_dir = resolve_location(destination)
        if not source or not target_dir or not target_dir.is_dir():
            return self._result(False, "Source ya destination location nahi mili.", error="PathNotFound")
        target = target_dir / source.name
        if target.exists():
            return self._result(False, f"{target.name} destination mein pehle se exist karta hai.", error="AlreadyExists", path=str(target))
        try:
            if self.move:
                shutil.move(str(source), str(target))
                verified = target.exists() and not source.exists()
                action = "move"
            elif self.target_is_file:
                shutil.copy2(source, target)
                verified = target.is_file() and source.is_file()
                action = "copy"
            else:
                shutil.copytree(source, target)
                verified = target.is_dir() and source.is_dir()
                action = "copy"
            kind = "file" if self.target_is_file else "folder"
            return self._result(verified, f"Ho gaya, {source.name} {kind} {location_label(target_dir)} mein {action} kar diya.", path=str(target), source=str(source), destination=str(target_dir))
        except OSError as exc:
            return self._result(False, f"{source.name} transfer nahi ho paaya: {exc}", error="TransferFailed")


class MoveFileTool(_TransferTool):
    name = "move_file"
    description = "Moves a resolved file to Desktop, Documents, or Downloads and verifies the result."
    target_is_file = True
    move = True
    parameters = {"type": "object", "properties": {"path": {"type": "string"}, "destination": {"type": "string"}}, "required": ["path", "destination"]}
    def execute(self, path: str, destination: str) -> ToolResult: return self._transfer(path, destination)


class CopyFileTool(_TransferTool):
    name = "copy_file"
    description = "Copies a resolved file to Desktop, Documents, or Downloads and verifies both copies."
    target_is_file = True
    parameters = MoveFileTool.parameters
    def execute(self, path: str, destination: str) -> ToolResult: return self._transfer(path, destination)


class MoveFolderTool(_TransferTool):
    name = "move_folder"
    description = "Moves a resolved folder to Desktop, Documents, or Downloads and verifies the result."
    move = True
    parameters = MoveFileTool.parameters
    def execute(self, path: str, destination: str) -> ToolResult: return self._transfer(path, destination)


class CopyFolderTool(_TransferTool):
    name = "copy_folder"
    description = "Copies a resolved folder to Desktop, Documents, or Downloads and verifies both copies."
    parameters = MoveFileTool.parameters
    def execute(self, path: str, destination: str) -> ToolResult: return self._transfer(path, destination)


class OpenFolderTool(_FilesystemTool):
    name = "open_folder"
    description = "Opens an explicit folder in Windows File Explorer."
    parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    def execute(self, path: str) -> ToolResult:
        target = _safe_existing_path(path, want_file=False)
        if not target:
            return self._result(False, "Folder nahi mila.", error="FolderNotFound")
        try:
            subprocess.Popen(["explorer.exe", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return self._result(True, f"{target.name} folder khol diya.", path=str(target), location=location_label(target))
        except OSError as exc:
            return self._result(False, f"Folder open nahi ho paaya: {exc}", error="OpenFailed")


class OpenFileTool(_FilesystemTool):
    name = "open_file"
    description = "Opens an explicit file using its normal Windows application."
    parameters = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    def execute(self, path: str) -> ToolResult:
        target = _safe_existing_path(path, want_file=True)
        if not target:
            return self._result(False, "File nahi mili.", error="FileNotFound")
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
            return self._result(True, f"{target.name} file khol di.", path=str(target), location=location_label(target))
        except OSError as exc:
            return self._result(False, f"File open nahi ho paayi: {exc}", error="OpenFailed")


class ListDirectoryTool(_FilesystemTool):
    name = "list_directory"
    description = "Lists a concise summary of files and folders inside Desktop, Documents, Downloads, or a safe explicit location."
    parameters = {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]}

    def execute(self, location: str) -> ToolResult:
        directory = resolve_location(location)
        if not directory or not directory.exists() or not directory.is_dir():
            return self._result(False, "Location nahi mili.", error="LocationNotFound")
        try:
            entries = sorted(directory.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold()))
            summary = [{"name": entry.name, "type": "FOLDER" if entry.is_dir() else "FILE"} for entry in entries[:20] if not entry.name.startswith(".")]
            return self._result(True, f"{location_label(directory)} mein {len(entries)} items hain.", path=str(directory), items=summary, total_items=len(entries))
        except OSError as exc:
            return self._result(False, f"Folder list nahi ho paayi: {exc}", error="ListFailed")
