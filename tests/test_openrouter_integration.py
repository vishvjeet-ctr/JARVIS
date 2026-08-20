"""Tests for the OpenRouter LLM gateway and ElevenLabs integration."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from app.config import config
from app.agent.brain import JarvisBrain
from app.agent.llm_provider import OpenRouterProvider, LLMProvider, LLMProviderError, build_provider
from app.agent.memory import JarvisMemory


# --------------------------------------------------------------------------
# Fakes
# --------------------------------------------------------------------------
class FakeMessage:
    def __init__(self, tool_calls=None, content=None):
        self.tool_calls = tool_calls
        self.content = content


class FakeToolCall:
    def __init__(self, name, args_json):
        self.function = types.SimpleNamespace(name=name, arguments=args_json)


class FakeChoice:
    def __init__(self, message):
        self.message = message


class FakeResponse:
    def __init__(self, choice):
        self.choices = [choice]


class FakeCompletions:
    def __init__(self, client):
        self._client = client

    def create(self, **kwargs):
        self._client.calls.append(kwargs)
        return self._client._resp


class FakeChat:
    def __init__(self, client):
        self.completions = FakeCompletions(client)


class FakeClient:
    def __init__(self, response):
        self._resp = response
        self.calls = []
        self.chat = FakeChat(self)


class FakeProvider(LLMProvider):
    name = "fake"

    def __init__(self, chat_reply="Ho gaya, folder bana diya."):
        self.chat_reply = chat_reply
        self.model = "fake-model"

    def chat(self, messages, stream=False):
        return self.chat_reply

    def tool_call(self, messages, tools, tool_choice="auto"):
        return {"kind": "text", "content": self.chat_reply}


def _provider_with_response(response) -> OpenRouterProvider:
    p = OpenRouterProvider(api_key="sk-test-fake", model="test-model", base_url="https://example.com/v1")
    p._client = FakeClient(response)
    return p


def _brain_with_provider(provider) -> JarvisBrain:
    brain = JarvisBrain(memory=JarvisMemory())
    brain.llm_provider = provider
    return brain


# --------------------------------------------------------------------------
# build_provider
# --------------------------------------------------------------------------
def test_build_provider_none_when_no_keys(monkeypatch):
    monkeypatch.setattr(config, "openrouter_api_key", "")
    monkeypatch.setattr(config, "openai_api_key", "")
    monkeypatch.setattr(config, "gemini_api_key", "")
    assert build_provider() is None


def test_build_provider_openrouter_when_key_present(monkeypatch):
    monkeypatch.setattr(config, "openrouter_api_key", "sk-test-fake")
    monkeypatch.setattr(config, "llm_provider", "openrouter")
    provider = build_provider()
    assert isinstance(provider, OpenRouterProvider)
    assert provider.model == config.openrouter_model


def test_openrouter_provider_requires_key(monkeypatch):
    monkeypatch.setattr(config, "openrouter_api_key", "")
    with pytest.raises(LLMProviderError):
        OpenRouterProvider(api_key="", model="m", base_url="https://example.com/v1")


# --------------------------------------------------------------------------
# tool_call normalization
# --------------------------------------------------------------------------
def test_tool_call_parses_plan():
    tc = FakeToolCall("create_folder", '{"name": "Projects", "location": "Desktop"}')
    provider = _provider_with_response(FakeResponse(FakeChoice(FakeMessage(tool_calls=[tc]))))
    result = provider.tool_call([{"role": "user", "content": "Projects folder bana do"}], tools=[{"type": "function", "function": {"name": "create_folder", "parameters": {}}}])
    assert result["kind"] == "tool_calls"
    assert len(result["plan"]) == 1
    step = result["plan"][0]
    assert step["tool"] == "create_folder"
    assert step["args"] == {"name": "Projects", "location": "Desktop"}


def test_tool_call_bad_json_arguments_survives():
    tc = FakeToolCall("open_website", "not-json{")
    provider = _provider_with_response(FakeResponse(FakeChoice(FakeMessage(tool_calls=[tc]))))
    result = provider.tool_call([{"role": "user", "content": "kholo"}], tools=[])
    assert result["kind"] == "tool_calls"
    assert result["plan"][0]["args"] == {}


def test_tool_call_text_response():
    provider = _provider_with_response(FakeResponse(FakeChoice(FakeMessage(content="Namaste!"))))
    result = provider.tool_call([{"role": "user", "content": "hello"}], tools=[])
    assert result == {"kind": "text", "content": "Namaste!"}


# --------------------------------------------------------------------------
# brain._call_provider -> decision dict
# --------------------------------------------------------------------------
def test_call_provider_tool_call_decision():
    tc = FakeToolCall("create_folder", '{"name": "Projects", "location": "Desktop"}')
    provider = _provider_with_response(FakeResponse(FakeChoice(FakeMessage(tool_calls=[tc]))))
    brain = _brain_with_provider(provider)
    decision = brain._call_provider(provider, "Desktop par Projects folder bana do", [])
    assert decision["intent"] == "COMMAND"
    assert decision["plan"][0]["tool"] == "create_folder"
    assert decision["plan"][0]["args"]["name"] == "Projects"
    assert decision["plan"][0]["args"]["location"] == "Desktop"
    assert decision["llm_source"] == "openrouter"


def test_call_provider_conversation_decision():
    provider = _provider_with_response(FakeResponse(FakeChoice(FakeMessage(content="Aapka swagat hai."))))
    brain = _brain_with_provider(provider)
    decision = brain._call_provider(provider, "hello jarvis", [])
    assert decision["plan"] == []
    assert decision["speech_ack"] == "Aapka swagat hai."
    assert decision["intent"] in ("CONVERSATION", "GENERAL_KNOWLEDGE")
    assert decision["llm_source"] == "openrouter"


# --------------------------------------------------------------------------
# generate_final_response
# --------------------------------------------------------------------------
def test_generate_final_response_uses_provider():
    brain = _brain_with_provider(FakeProvider(chat_reply="Ho gaya, Projects folder bana diya."))
    report = {"success": True, "spoken_summary": "Folder created."}
    out = brain.generate_final_response("Projects folder bana do", {"llm_source": "fake"}, report)
    assert out == "Ho gaya, Projects folder bana diya."


def test_generate_final_response_skipped_for_offline_plan():
    """When the semantic engine (not the LLM) made the plan, no second LLM call."""
    brain = _brain_with_provider(FakeProvider(chat_reply="should not be used"))
    report = {"success": True, "spoken_summary": "Folder created."}
    assert brain.generate_final_response("x", {}, report) is None


def test_generate_final_response_skipped_on_failure():
    brain = _brain_with_provider(FakeProvider())
    assert brain.generate_final_response("x", {"llm_source": "fake"}, {"success": False}) is None


def test_generate_final_response_none_without_provider():
    brain = JarvisBrain(memory=JarvisMemory())
    brain.llm_provider = None
    assert brain.generate_final_response("x", {}, {"success": True}) is None


def test_generate_final_response_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(config, "llm_final_response", False)
    brain = _brain_with_provider(FakeProvider())
    assert brain.generate_final_response("x", {}, {"success": True}) is None


def test_generate_final_response_fallback_on_error():
    class BoomProvider(LLMProvider):
        name = "boom"

        def chat(self, messages, stream=False):
            raise LLMProviderError("boom")

        def tool_call(self, messages, tools, tool_choice="auto"):
            raise LLMProviderError("boom")

    brain = _brain_with_provider(BoomProvider())
    assert brain.generate_final_response("x", {"llm_source": "boom"}, {"success": True}) is None


# --------------------------------------------------------------------------
# ElevenLabs uses configured model id
# --------------------------------------------------------------------------
def test_elevenlabs_uses_configured_model_id(monkeypatch):
    from app.voice import tts as tts_mod
    captured = {}

    class FakeResp:
        status_code = 200
        content = b"fake-audio-bytes"

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["payload"] = json
        captured["headers"] = headers
        return FakeResp()

    import requests as requests_mod
    monkeypatch.setattr(requests_mod, "post", fake_post)
    monkeypatch.setattr(tts_mod.VoiceTTS, "_play_audio_file", lambda self, f: True)
    monkeypatch.setattr(config, "elevenlabs_model_id", "eleven_multilingual_v2")
    monkeypatch.setattr(config, "elevenlabs_api_key", "sk-fake-eleven")

    service = tts_mod.VoiceTTS.__new__(tts_mod.VoiceTTS)
    service.voice_id = "voice-123"
    service.elevenlabs_key = "sk-fake-eleven"
    service.provider = "elevenlabs"

    ok = service._speak_elevenlabs("Hello, test.")
    assert ok is True
    assert captured["payload"]["model_id"] == "eleven_multilingual_v2"
    assert captured["payload"]["text"] == "Hello, test."


def test_elevenlabs_speed_gated_by_model(monkeypatch):
    from app.voice import tts as tts_mod
    captured = {}

    class FakeResp:
        status_code = 200
        content = b"fake-audio-bytes"

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["payload"] = json
        return FakeResp()

    import requests as requests_mod
    monkeypatch.setattr(requests_mod, "post", fake_post)
    monkeypatch.setattr(tts_mod.VoiceTTS, "_play_audio_file", lambda self, f: True)
    monkeypatch.setattr(config, "elevenlabs_api_key", "sk-fake-eleven")
    monkeypatch.setattr(config, "jarvis_speech_speed", 1.2)

    service = tts_mod.VoiceTTS.__new__(tts_mod.VoiceTTS)
    service.voice_id = "voice-123"
    service.elevenlabs_key = "sk-fake-eleven"
    service.provider = "elevenlabs"

    # Legacy v2 model: speed must NOT be sent (API rejects it)
    monkeypatch.setattr(config, "elevenlabs_model_id", "eleven_multilingual_v2")
    service._speak_elevenlabs("Hello, test.")
    assert "speed" not in captured["payload"]

    # v3 model: speed IS sent
    monkeypatch.setattr(config, "elevenlabs_model_id", "eleven_multilingual_v3")
    service._speak_elevenlabs("Hello, test.")
    assert captured["payload"].get("speed") == 1.2


# --------------------------------------------------------------------------
# TTS fallback chain: ElevenLabs -> Edge neural -> SAPI5 (never silent)
# --------------------------------------------------------------------------
def test_tts_falls_back_through_chain(monkeypatch):
    import threading
    from app.voice import tts as tts_mod

    service = tts_mod.VoiceTTS.__new__(tts_mod.VoiceTTS)
    service.elevenlabs_key = "sk-fake"
    service.provider = "elevenlabs"
    service.voice_id = "voice-123"
    service._lock = threading.Lock()
    service._stop_event = threading.Event()
    service._on_speaking_start = None
    service._on_speaking_done = None

    calls = []
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_elevenlabs", lambda self, t, lang_mode="english": False)
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_edge_tts", lambda self, t, lang_mode="english": (calls.append("edge") or False))
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_sapi5", lambda self, t, lang_mode="english": calls.append("sapi5"))

    service._do_speak("Hello test.")
    assert calls == ["edge", "sapi5"]


def test_tts_sapi5_provider_skips_edge(monkeypatch):
    import threading
    from app.voice import tts as tts_mod

    service = tts_mod.VoiceTTS.__new__(tts_mod.VoiceTTS)
    service.elevenlabs_key = ""
    service.provider = "sapi5"
    service.voice_id = "voice-123"
    service._lock = threading.Lock()
    service._stop_event = threading.Event()
    service._on_speaking_start = None
    service._on_speaking_done = None

    calls = []
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_elevenlabs", lambda self, t, lang_mode="english": False)
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_edge_tts", lambda self, t, lang_mode="english": (calls.append("edge") or True))
    monkeypatch.setattr(tts_mod.VoiceTTS, "_speak_sapi5", lambda self, t, lang_mode="english": calls.append("sapi5"))

    service._do_speak("Hello test.")
    assert calls == ["sapi5"]


# --------------------------------------------------------------------------
# Health check runs without crashing
# --------------------------------------------------------------------------
def test_health_check_runs():
    from app.health import run_system_check
    checks = run_system_check(live=False)
    assert len(checks) == 7
    names = {c["name"] for c in checks}
    assert names == {"Microphone", "STT", "OpenRouter", "ElevenLabs", "Windows", "Chrome", "Filesystem"}
