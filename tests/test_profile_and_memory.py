import pytest
from app.agent.profile import profile_manager, UserProfileManager
from app.agent.agent import JarvisAgent
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory


def test_user_profile_loading():
    assert profile_manager.user_name == "Vishvjeet"
    assert profile_manager.assistant_name == "JARVIS"
    assert "Vishvjeet" in profile_manager.get_system_prompt_context()


def test_ask_user_name_devanagari():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("मेरा नाम क्या है?")
    assert res.get("status") == "answered"
    assert res.get("intent") == "PERSONAL_MEMORY"
    assert "Vishvjeet" in res.get("response", "")


def test_ask_user_name_hinglish():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("Jarvis, mera naam kya hai?")
    assert res.get("status") == "answered"
    assert res.get("intent") == "PERSONAL_MEMORY"
    assert "Vishvjeet" in res.get("response", "")


def test_ask_user_name_english():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("What is my name?")
    assert res.get("status") == "answered"
    assert res.get("intent") == "PERSONAL_MEMORY"
    assert "Vishvjeet" in res.get("response", "")


def test_who_are_you():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("Who are you?")
    assert "JARVIS" in res.get("response", "")
