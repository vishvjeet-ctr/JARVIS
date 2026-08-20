import pytest
from app.agent.contacts import contact_manager, ContactManager, ContactRecord
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.agent.agent import JarvisAgent
from app.tools import tool_registry


def test_contact_resolver_exact_and_alias():
    # Test Amit
    res_amit = contact_manager.resolve_contact("Amit")
    assert res_amit.matched is True
    assert res_amit.name == "Amit Sharma"
    assert res_amit.contact_id == "cnt_001"
    assert res_amit.phone == "+919876543210"

    # Test Priya
    res_priya = contact_manager.resolve_contact("Priya")
    assert res_priya.matched is True
    assert res_priya.name == "Priya Patel"
    assert res_priya.contact_id == "cnt_004"


def test_phonetic_voice_recognition_fix():
    # Test STT phonetic variation "Rage" -> "Raj"
    # When multiple Rajs exist, it correctly identifies ambiguity
    res = contact_manager.resolve_contact("Rage")
    assert res.is_ambiguous is True or res.matched is True


def test_contact_ambiguity_no_guessing():
    # "Raj" matches both Raj Kumar (cnt_002) and Raj Sharma (cnt_003)
    res = contact_manager.resolve_contact("Raj")
    assert res.is_ambiguous is True
    assert len(res.candidate_matches) >= 2
    assert "multiple contacts" in res.ambiguity_prompt.lower() or "kaunse raj" in res.ambiguity_prompt.lower()


def test_contact_full_name_disambiguation():
    # When full name is given, matches uniquely with high confidence
    res = contact_manager.resolve_contact("Raj Kumar")
    assert res.matched is True
    assert res.is_ambiguous is False
    assert res.name == "Raj Kumar"
    assert res.contact_id == "cnt_002"


def test_call_amit_then_call_raj_no_leakage():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    # Step 1: Call Amit
    res1 = brain.plan_and_reason("Call Amit", schemas)
    assert res1["intent"] == "CALL_CONTACT"
    assert len(res1["plan"]) == 1
    assert res1["plan"][0]["tool"] == "call_contact"
    assert res1["plan"][0]["args"]["contact_id"] == "cnt_001"
    assert res1["plan"][0]["args"]["contact_name"] == "Amit Sharma"

    # Step 2: Now call Raj Kumar -> Must NOT call Amit!
    res2 = brain.plan_and_reason("Now call Raj Kumar", schemas)
    assert res2["intent"] == "CALL_CONTACT"
    assert len(res2["plan"]) == 1
    assert res2["plan"][0]["tool"] == "call_contact"
    assert res2["plan"][0]["args"]["contact_id"] == "cnt_002"
    assert res2["plan"][0]["args"]["contact_name"] == "Raj Kumar"
    assert res2["plan"][0]["args"]["contact_name"] != "Amit Sharma"


def test_pronoun_followup():
    memory = JarvisMemory()
    # Simulate established active contact: Amit Sharma
    memory.set_resolved_contact({
        "id": "cnt_001",
        "name": "Amit Sharma",
        "phone": "+919876543210",
        "email": "amit.sharma@example.com",
    })
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    # User says "Usko message karo ki main 8 baje aaunga"
    res = brain.plan_and_reason("Usko message karo ki main 8 baje aaunga", schemas)
    assert res["intent"] == "MESSAGE_CONTACT"
    assert len(res["plan"]) == 1
    assert res["plan"][0]["tool"] == "send_whatsapp"
    assert res["plan"][0]["args"]["contact_id"] == "cnt_001"
    assert res["plan"][0]["args"]["contact"] == "Amit Sharma"
    assert "8 baje" in res["plan"][0]["args"]["message"] or "aaunga" in res["plan"][0]["args"]["message"]


def test_explicit_name_overrides_previous_pronoun():
    memory = JarvisMemory()
    # Previous contact in memory was Amit Sharma
    memory.set_resolved_contact({
        "id": "cnt_001",
        "name": "Amit Sharma",
        "phone": "+919876543210",
    })
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    # Now explicit command mentions Priya
    res = brain.plan_and_reason("Priya ko message karo ki meeting cancel ho gayi", schemas)
    assert res["intent"] == "MESSAGE_CONTACT"
    assert len(res["plan"]) == 1
    assert res["plan"][0]["args"]["contact_id"] == "cnt_004"
    assert res["plan"][0]["args"]["contact"] == "Priya Patel"
