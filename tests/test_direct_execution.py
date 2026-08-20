import pytest
import os
from pathlib import Path
from app.tools import tool_registry
from app.tools.apps import OpenApplicationTool
from app.tools.notepad import NotepadTool
from app.tools.vscode import VSCodeTool
from app.tools.filesystem import CreateFileTool, WriteFileTool
from app.tools.search import SearchWebTool
from app.voice.tts import tts_service, test_voice as run_test_voice
from app.agent.agent import JarvisAgent


def test_open_chrome():
    tool = tool_registry.get_tool("open_application")
    assert tool is not None
    res = tool.execute("chrome")
    assert res.success is True
    assert "Chrome" in res.message or "open" in res.message.lower()


def test_open_notepad():
    tool = tool_registry.get_tool("open_notepad")
    assert tool is not None
    res = tool.execute(content="Hello from JARVIS test note.")
    assert res.success is True
    assert "Notepad" in res.message


def test_open_vscode(tmp_path):
    tool = tool_registry.get_tool("open_vscode")
    assert tool is not None
    res = tool.execute(
        filename="hello.py",
        code='print("Hello World")\n',
        run=True,
        directory=str(tmp_path),
    )
    assert res.success is True
    assert "hello.py" in res.message.lower() or "ready" in res.message.lower()
    assert (tmp_path / "hello.py").exists()
    assert "Hello World" in res.data.get("output", "")


def test_create_python_file(tmp_path):
    create_tool = tool_registry.get_tool("create_file")
    assert create_tool is not None
    target_file = tmp_path / "sample.py"
    res = create_tool.execute(filepath=str(target_file), content='print("JARVIS File Test")')
    assert res.success is True
    assert target_file.exists()


def test_write_file(tmp_path):
    write_tool = tool_registry.get_tool("write_file")
    assert write_tool is not None
    target_file = tmp_path / "output.txt"
    res = write_tool.execute(filepath=str(target_file), content="Line 1\n")
    assert res.success is True
    assert target_file.read_text(encoding="utf-8") == "Line 1\n"


def test_search_web():
    search_tool = tool_registry.get_tool("search_web")
    assert search_tool is not None
    res = search_tool.execute(query="latest AI news", num_results=2)
    assert res.success is True
    assert len(res.data.get("results", [])) >= 1


def test_tts():
    diag = run_test_voice("Hello Vishvjeet sir, this is a JARVIS voice test.")
    assert diag["overall_status"] == "PASS"
    assert diag["audio_playback"] == "PASS"


def test_agent_commands_direct():
    agent = JarvisAgent()
    # Disable blocking audio output during quick unit test
    agent.tts._do_speak = lambda text: None

    # Test 1: Open Chrome command
    res1 = agent.process_command("Open Chrome")
    assert res1.get("success") is True or "Chrome" in res1.get("spoken_summary", "")

    # Test 2: What is Python question
    res2 = agent.process_command("What is Python?")
    assert "python" in (res2.get("response") or res2.get("spoken_summary") or "").lower()

    # Test 3: Search web
    res3 = agent.process_command("Search the latest AI news")
    assert res3.get("success") is True or "AI" in res3.get("spoken_summary", "")

    # Test 4: Create Python Hello World
    res4 = agent.process_command("VS Code kholo aur Python mein Hello World likho")
    assert res4.get("success") is True or "VS Code" in res4.get("spoken_summary", "")


def test_all_20_tools_registered():
    expected_tools = [
        "open_application",
        "close_application",
        "open_website",
        "search_web",
        "click",
        "double_click",
        "type_text",
        "keypress",
        "hotkey",
        "screenshot",
        "find_element",
        "open_notepad",
        "open_vscode",
        "create_file",
        "write_file",
        "run_command",
        "find_file",
        "send_email",
        "search_contact",
        "send_whatsapp",
        "call_contact",
    ]
    registered = tool_registry.list_tools()
    for t in expected_tools:
        assert t in registered, f"Tool '{t}' was not found in registered tools: {registered}"
