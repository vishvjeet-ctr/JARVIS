import pytest
from app.agent.agent import JarvisAgent
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.tools import tool_registry


def test_prime_minister_hindi_devanagari():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("भारत के प्रधानमंत्री कौन हैं?")
    assert res.get("status") == "answered"
    assert "नरेंद्र मोदी" in res.get("response", "") or "Narendra Modi" in res.get("response", "")


def test_prime_minister_hindi_vartaman():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("भारत के वर्तमान प्रधानमंत्री कौन हैं?")
    assert res.get("status") == "answered"
    assert "नरेंद्र मोदी" in res.get("response", "") or "Narendra Modi" in res.get("response", "")


def test_prime_minister_english():
    agent = JarvisAgent()
    agent.tts._do_speak = lambda text: None

    res = agent.process_command("Who is the Prime Minister of India?")
    assert res.get("status") == "answered"
    assert "Narendra Modi" in res.get("response", "")


def test_latest_india_news_search():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Latest India news search karo.", schemas)
    assert res["intent"] in ["WEB_SEARCH", "CURRENT_INFORMATION"]
    assert len(res["plan"]) >= 1
    assert res["plan"][0]["tool"] == "search_web"
    assert "india news" in res["plan"][0]["args"]["query"].lower() or "latest" in res["plan"][0]["args"]["query"].lower()


def test_current_info_intent():
    memory = JarvisMemory()
    brain = JarvisBrain(memory=memory)
    schemas = tool_registry.get_schemas()

    res = brain.plan_and_reason("Recent plane crash kya hua?", schemas)
    assert res["intent"] in ["WEB_SEARCH", "CURRENT_INFORMATION"]
    assert res["plan"][0]["tool"] == "search_web"
