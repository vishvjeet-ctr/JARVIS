import pytest
from app.agent.agent import JarvisAgent


from app.tools import tool_registry
from app.tools.base import ToolResult


def test_full_compound_voice_command_workflow(monkeypatch):
    agent = JarvisAgent()
    # Disable actual TTS speaking during test run to run quickly
    agent.tts._do_speak = lambda text: None

    # Mock WhatsApp tool to return verified success for workflow test
    whatsapp_tool = tool_registry.get_tool("send_whatsapp")
    monkeypatch.setattr(whatsapp_tool, "execute", lambda *args, **kwargs: ToolResult(
        success=True, message="Ho gaya, Amit ko I'll reach at 8 PM bhej diya.", verified=True, data={"contact": "Amit", "status": "sent"}
    ))

    command = (
        "Jarvis, open WhatsApp, send Amit a message saying I'll reach at 8 PM, "
        "then open Notepad and write an apology email, "
        "and after that open VS Code and create a Python Hello World program."
    )

    report = agent.process_command(command)

    assert report["success"] is True
    assert report["completed_steps"] == 3
    assert "Amit" in report["spoken_summary"] or "messaged" in report["spoken_summary"]
    assert "Notepad" in report["spoken_summary"]
    assert "VS Code" in report["spoken_summary"] or "Python" in report["spoken_summary"]


def test_stop_voice_command():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    report = agent.process_command("Jarvis, stop")
    assert report["status"] == "stopped"
    assert "Standing by" in report["message"]


def test_conversation_status_check():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    report = agent.process_command("Jarvis, are you there?")
    assert report["status"] in ["conversation", "no_plan"]
    assert "Vishvjeet" in report["response"] or "Always" in report["response"]
