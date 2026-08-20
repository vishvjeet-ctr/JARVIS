from pathlib import Path

from app.agent.brain import JarvisBrain
from app.agent.file_selection import resolve_file_selection
from app.agent.memory import JarvisMemory
from app.tools.filesystem import (
    CopyFolderTool,
    CreateFolderTool,
    DeleteFolderTool,
    MoveFolderTool,
    RenameFolderTool,
    find_folders_by_name,
)


def test_verified_folder_tool_lifecycle_in_temp_directory(tmp_path):
    created = CreateFolderTool().execute(folderpath=str(tmp_path / "TestFolder"))
    assert created.success and Path(created.data["path"]).is_dir()

    renamed = RenameFolderTool().execute(created.data["path"], "DemoFolder")
    assert renamed.success and Path(renamed.data["path"]).is_dir()

    destination = tmp_path / "Destination"
    destination.mkdir()
    moved = MoveFolderTool().execute(renamed.data["path"], str(destination))
    # Explicit temporary destinations are allowed for direct tools/tests.
    assert moved.success and Path(moved.data["path"]).is_dir()

    copied_to = tmp_path / "CopyDestination"
    copied_to.mkdir()
    copied = CopyFolderTool().execute(moved.data["path"], str(copied_to))
    assert copied.success and Path(copied.data["path"]).is_dir() and Path(moved.data["path"]).is_dir()

    deleted = DeleteFolderTool().execute(copied.data["path"])
    assert deleted.success and not Path(copied.data["path"]).exists()


def test_file_selection_supports_ordinal_and_location():
    candidates = [
        {"name": "Projects", "location": "Desktop/Projects", "path": "C:/Desktop/Projects"},
        {"name": "Projects", "location": "Documents/Projects", "path": "C:/Documents/Projects"},
    ]
    assert resolve_file_selection("second wala", candidates) == 1
    assert resolve_file_selection("Desktop wala", candidates) == 0


def test_voice_folder_ambiguity_preserves_original_task(monkeypatch):
    brain = JarvisBrain(memory=JarvisMemory())
    candidates = [
        {"name": "Projects", "path": "C:/Desktop/Projects", "location": "Desktop/Projects", "is_empty": True},
        {"name": "Projects", "path": "C:/Documents/Projects", "location": "Documents/Projects", "is_empty": False},
    ]
    monkeypatch.setattr("app.agent.brain.find_folders_by_name", lambda *args, **kwargs: candidates)
    asked = brain.plan_and_reason("Projects folder delete kar do", [])
    assert asked["intent"] == "FILESYSTEM"
    assert "do folders" in asked["speech_ack"]
    pending = brain.memory.get_pending_filesystem_task()
    # The real folder name keeps the user's capitalization ("Projects", not "projects").
    assert pending["target_name"] == "Projects"
    assert pending["state"] == "AWAITING_SELECTION"

    selected = brain.plan_and_reason("Documents wala", [])
    assert selected["intent"] == "FILESYSTEM"
    assert selected["plan"] == []
    assert "delete" in selected["speech_ack"].lower()

    confirmed = brain.plan_and_reason("haan", [])
    assert confirmed["intent"] == "CONFIRMATION_ACCEPTED"
    assert confirmed["plan"][0]["tool"] == "delete_folder"
    assert confirmed["plan"][0]["args"]["path"] == "C:/Documents/Projects"


def test_voice_create_and_editor_commands_route_correctly():
    brain = JarvisBrain(memory=JarvisMemory())
    create = brain.plan_and_reason("Desktop par TestFolder bana do", [])
    assert create["plan"][0]["tool"] == "create_folder"
    assert create["plan"][0]["args"] == {"name": "TestFolder", "location": "Desktop"}
    vscode = brain.plan_and_reason("VS Code kholo aur Python mein Hello World likho", [])
    assert any(step["tool"] == "open_vscode" for step in vscode["plan"])


def test_new_command_cancels_pending_filesystem_selection():
    brain = JarvisBrain(memory=JarvisMemory())
    brain.memory.set_pending_filesystem_task({
        "action": "DELETE",
        "target_type": "FOLDER",
        "target_name": "Projects",
        "candidates": [{"name": "Projects", "path": "C:/Desktop/Projects", "location": "Desktop/Projects", "is_empty": True}],
    })
    replacement = brain.plan_and_reason("Chrome kholo", [])
    assert replacement["plan"][0]["tool"] == "open_chrome"
    assert brain.memory.get_pending_filesystem_task() is None
