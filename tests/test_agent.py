import pytest
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.tools import tool_registry


def test_brain_whatsapp_parsing():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Jarvis, send Amit a message saying I'll reach at 8 PM", schemas)
    assert res["intent"] in ["COMMAND", "MESSAGE_CONTACT"]
    assert len(res["plan"]) >= 1
    step = res["plan"][0]
    assert step["tool"] == "send_whatsapp"
    assert "amit" in step["args"]["contact"].lower()
    assert "8 pm" in step["args"]["message"].lower() or "reach" in step["args"]["message"].lower()


def test_brain_notepad_parsing():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Jarvis, open Notepad and write an apology email", schemas)
    assert res["intent"] in ["COMMAND", "CODE_TASK", "FILE_OPERATION"]
    assert len(res["plan"]) >= 1
    step = res["plan"][0]
    assert step["tool"] == "open_notepad"
    assert step["args"]["content"] is not None
    assert "apolog" in step["args"]["content"].lower()


def test_brain_vscode_parsing():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Jarvis, open VS Code and write Hello World in Python", schemas)
    assert res["intent"] in ["COMMAND", "CODE_TASK"]
    assert len(res["plan"]) >= 1
    step = res["plan"][0]
    assert step["tool"] == "open_vscode"
    assert "hello" in step["args"]["filename"].lower()
    assert "print" in step["args"]["code"].lower()


def test_brain_multi_step_compound_command():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    command = (
        "Jarvis, open WhatsApp, send Amit a message saying I'll reach at 8 PM, "
        "then open Notepad and write an apology email, "
        "and after that open VS Code and create a Python Hello World program."
    )
    res = brain.plan_and_reason(command, schemas)
    assert res["intent"] in ["COMMAND", "MULTI_STEP_TASK"]
    assert len(res["plan"]) == 3

    tools_in_plan = [s["tool"] for s in res["plan"]]
    assert "send_whatsapp" in tools_in_plan
    assert "open_notepad" in tools_in_plan
    assert "open_vscode" in tools_in_plan


def test_pronoun_resolution():
    memory = JarvisMemory()
    memory.set_resolved_contact({"id": "cnt_001", "name": "Amit Sharma"})
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Message him that I'm coming soon", schemas)
    assert res["intent"] in ["COMMAND", "MESSAGE_CONTACT"]
    assert res["plan"][0]["tool"] == "send_whatsapp"
    assert "amit" in res["plan"][0]["args"]["contact"].lower()
