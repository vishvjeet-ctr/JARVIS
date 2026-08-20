"""Targeted tests for the three CRITICAL execution fixes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory


import re


def _clean(text):
    """Mirror production: strip trailing punctuation before parsing."""
    return re.sub(r"[,\.!?।]+$", "", text.strip()).strip()


def parse_message(brain, text):
    res = brain._extract_generic_message(_clean(text))
    if not res:
        return None
    return res["contact"], res["message"]


def plan_tool(brain, text):
    res = brain._parse_single_clause(_clean(text), 1)
    if not res:
        return None
    if "direct_response" in res:
        return {"direct_response": res["direct_response"]}
    if "is_ambiguous" in res:
        return {"is_ambiguous": True}
    if "step_plan" not in res:
        return None
    sp = res["step_plan"]
    return {"tool": sp["tool"], "args": sp["args"], "intent": res.get("intent")}


def test_message_person_separation():
    brain = JarvisBrain(memory=JarvisMemory())
    cases = [
        ("Gokul ko Hi message send kar do.", "gokul", "hi"),
        ("Gokul ko Hi bhej do.", "gokul", "hi"),
        ("Anshu ko Hi bhej do.", "anshu", "hi"),
        ("Anshu bhaiya ko hello send kar do.", "anshu bhaiya", "hello"),
        ("Gokul ko message karo ki main kal aaunga.", "gokul", "main kal aaunga"),
        ("Raj ko bol do meeting 5 baje hai.", "raj", "meeting 5 baje hai"),
        ("Raj ko bolo main kal aaunga.", "raj", "main kal aaunga"),
        ("Priya ko good morning bhej do.", "priya", "good morning"),
        ("Radhe Shyam ko WhatsApp pe Hi send karo.", "radhe shyam", "hi"),
    ]
    failures = []
    for text, want_contact, want_msg in cases:
        parsed = parse_message(brain, text)
        if parsed is None:
            failures.append("NO MATCH: " + repr(text))
            continue
        contact, msg = parsed
        if contact.casefold() != want_contact:
            failures.append("CONTACT WRONG: %r -> %r" % (text, contact))
        if msg.casefold() != want_msg:
            failures.append("MESSAGE WRONG: %r -> %r" % (text, msg))
    assert not failures, "\n".join(failures)


def test_send_message_plan():
    brain = JarvisBrain(memory=JarvisMemory())
    plan = plan_tool(brain, "Gokul ko Hi message send kar do")
    assert plan and plan["tool"] == "send_whatsapp", plan
    assert plan["args"]["message"].casefold() == "hi", plan["args"]
    assert plan["args"]["contact"].casefold() == "gokul", plan["args"]
    assert plan["intent"] == "MESSAGE_CONTACT", plan


def test_folder_create_is_not_message():
    brain = JarvisBrain(memory=JarvisMemory())
    for text in [
        "Desktop par TestJarvis naam ka folder bana do",
        "Projects naam ka folder bana do",
        "Is naam se ek folder create kar do Projects",
    ]:
        parsed = parse_message(brain, text)
        assert parsed is None, repr(text) + " wrongly parsed as message: " + repr(parsed)
    plan = plan_tool(brain, "Desktop par TestJarvis naam ka folder bana do")
    assert plan and plan["tool"] == "create_folder", plan
    assert plan["args"]["name"].casefold() == "testjarvis", plan["args"]
    assert plan["args"]["location"].casefold() == "desktop", plan["args"]
    assert plan["intent"] == "FILESYSTEM", plan


def test_vscode_folder_plan():
    brain = JarvisBrain(memory=JarvisMemory())
    for text in [
        "TestJarvis folder VS Code mein open kar do",
        "Projects naam ka folder VS Code mein open kar do",
        "VS Code mein Projects folder open kar do",
        "Projects folder VS Code mein open karo",
    ]:
        plan = plan_tool(brain, text)
        assert plan and plan["tool"] == "open_folder_in_vscode", repr(text) + " -> " + repr(plan)


def test_vscode_context_followup():
    brain = JarvisBrain(memory=JarvisMemory())
    brain.memory.update_entity("last_folder", str(Path.home() / "Desktop" / "JARVIS"))
    plan = plan_tool(brain, "Ab isko VS Code mein open karo")
    assert plan and plan["tool"] == "open_folder_in_vscode", plan
    assert plan["args"].get("path") and "JARVIS" in plan["args"]["path"], plan["args"]


def test_vscode_code_still_works():
    brain = JarvisBrain(memory=JarvisMemory())
    plan = plan_tool(brain, "Python file hello.py VS Code mein banao")
    assert plan and plan["tool"] == "open_vscode", plan


def test_delete_folder_search():
    brain = JarvisBrain(memory=JarvisMemory())
    plan = plan_tool(brain, "TestJarvis folder delete kar do")
    assert plan, plan


def test_jarvis_as_folder_name_not_stripped():
    brain = JarvisBrain(memory=JarvisMemory())
    plan = plan_tool(brain, "Desktop par JARVIS naam ka folder bana do")
    assert plan and plan["tool"] == "create_folder", plan
    assert plan["args"]["name"].casefold() == "jarvis", plan["args"]


def test_vscode_folder_first_phrasing_context():
    brain = JarvisBrain(memory=JarvisMemory())
    brain.memory.update_entity("last_folder", str(Path.home() / "Desktop" / "JARVIS"))
    # "JARVIS folder VS Code mein open kar do" → wake word stripped → "folder VS Code mein open kar do"
    plan = plan_tool(brain, "folder VS Code mein open kar do")
    assert plan and plan["tool"] == "open_folder_in_vscode", plan
    assert plan["args"].get("path") and "JARVIS" in plan["args"]["path"], plan["args"]


def test_delete_folder_context_fallback():
    brain = JarvisBrain(memory=JarvisMemory())
    brain.memory.update_entity("last_folder", str(Path.home() / "Desktop" / "JARVIS"))
    # "JARVIS folder delete kar do" → wake word stripped → "folder delete kar do".
    # In the test env the folder does not exist, so we expect either a
    # delete_folder plan using the context name, or an honest "not found" reply.
    plan = plan_tool(brain, "folder delete kar do")
    assert plan, plan
    if "tool" in plan:
        assert plan["tool"] == "delete_folder", plan
        assert "jarvis" in str(plan["args"]).casefold(), plan["args"]


if __name__ == "__main__":
    for fn in [test_message_person_separation, test_send_message_plan, test_folder_create_is_not_message,
               test_vscode_folder_plan, test_vscode_context_followup, test_vscode_code_still_works,
               test_delete_folder_search, test_jarvis_as_folder_name_not_stripped,
               test_vscode_folder_first_phrasing_context, test_delete_folder_context_fallback]:
        fn()
        print("PASS: " + fn.__name__)
    print("ALL CRITICAL FIX TESTS PASSED")
