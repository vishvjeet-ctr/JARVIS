"""Startup health check panel for JARVIS.

Every component is tested independently and a failure is a WARNING, never a
crash — JARVIS stays online with optional components degraded (spec §25).
Keys are never printed.
"""
import logging
import time
from typing import Any, Dict, List

from app.config import config, CACHE_DIR

logger = logging.getLogger("JARVIS.Health")


def _check_microphone() -> Dict[str, Any]:
    try:
        import speech_recognition as sr
        names = sr.Microphone.list_microphone_names()
        ok = len(names) > 0
        return {"name": "Microphone", "ok": ok,
                "detail": f"{len(names)} device(s) found" if ok else "No microphone found"}
    except Exception as e:
        return {"name": "Microphone", "ok": False, "detail": str(e)[:120]}


def _check_stt() -> Dict[str, Any]:
    try:
        import speech_recognition as sr  # noqa: F401
        return {"name": "STT", "ok": True, "detail": f"provider={config.stt_provider}"}
    except Exception as e:
        return {"name": "STT", "ok": False, "detail": str(e)[:120]}


def _check_openrouter(live: bool) -> Dict[str, Any]:
    if not config.openrouter_api_key:
        return {"name": "OpenRouter", "ok": False, "warn": True,
                "detail": "API key not configured - offline semantic engine active"}
    if not live:
        return {"name": "OpenRouter", "ok": True,
                "detail": f"key set, model={config.openrouter_model} (live ping skipped)"}
    try:
        from app.agent.llm_provider import OpenRouterProvider
        provider = OpenRouterProvider()
        start = time.time()
        reply = provider.chat([{"role": "user", "content": "Reply with the single word OK."}])
        elapsed = round((time.time() - start) * 1000)
        ok = bool(reply)
        return {"name": "OpenRouter", "ok": ok, "detail": f"live ping OK ({elapsed} ms)" if ok else f"empty reply ({elapsed} ms)"}
    except Exception as e:
        return {"name": "OpenRouter", "ok": False, "detail": str(e)[:120]}


def _check_elevenlabs(live: bool) -> Dict[str, Any]:
    if not config.elevenlabs_api_key:
        return {"name": "ElevenLabs", "ok": False, "warn": True,
                "detail": "API key not configured - offline TTS fallback active"}
    if not live:
        return {"name": "ElevenLabs", "ok": True,
                "detail": f"key + voice configured (model={config.elevenlabs_model_id}, live test skipped)"}
    try:
        import requests
        # Some keys are restricted to synthesis only (no user/voices read
        # permission), so validate by performing a tiny real TTS request.
        resp = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{config.elevenlabs_voice_id}",
            headers={
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": config.elevenlabs_api_key,
            },
            json={
                "text": "Test.",
                "model_id": config.elevenlabs_model_id,
                "voice_settings": {
                    "stability": config.jarvis_stability,
                    "similarity_boost": config.jarvis_similarity,
                    "style": config.jarvis_style,
                    "use_speaker_boost": True,
                },
            },
            timeout=12,
        )
        ok = resp.status_code == 200 and bool(resp.content)
        detail = "API key valid - synthesis OK" if ok else f"HTTP {resp.status_code}: {resp.text[:120]}"
        return {"name": "ElevenLabs", "ok": ok, "detail": detail}
    except Exception as e:
        return {"name": "ElevenLabs", "ok": False, "detail": str(e)[:120]}


def _check_windows_automation() -> Dict[str, Any]:
    try:
        import pywinauto  # noqa: F401
        import pyautogui  # noqa: F401
        return {"name": "Windows", "ok": True, "detail": "pywinauto + pyautogui ready"}
    except Exception as e:
        return {"name": "Windows", "ok": False, "detail": str(e)[:120]}


def _check_browser_automation() -> Dict[str, Any]:
    try:
        from app.tools import browser  # noqa: F401
        return {"name": "Chrome", "ok": True, "detail": "browser automation ready"}
    except Exception as e:
        return {"name": "Chrome", "ok": False, "detail": str(e)[:120]}


def _check_filesystem() -> Dict[str, Any]:
    try:
        probe = CACHE_DIR / "health_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        ok = probe.exists()
        probe.unlink(missing_ok=True)
        return {"name": "Filesystem", "ok": ok, "detail": "read/write OK" if ok else "probe failed"}
    except Exception as e:
        return {"name": "Filesystem", "ok": False, "detail": str(e)[:120]}


def run_system_check(live: bool = False) -> List[Dict[str, Any]]:
    """Runs all component checks. `live=True` pings OpenRouter + ElevenLabs."""
    return [
        _check_microphone(),
        _check_stt(),
        _check_openrouter(live),
        _check_elevenlabs(live),
        _check_windows_automation(),
        _check_browser_automation(),
        _check_filesystem(),
    ]


def print_system_check(live: bool = False) -> List[Dict[str, Any]]:
    checks = run_system_check(live=live)
    print("\n" + "=" * 46)
    print("           JARVIS SYSTEM CHECK")
    print("=" * 46)
    for c in checks:
        mark = "[ OK ]" if c["ok"] else ("[WARN]" if c.get("warn") else "[FAIL]")
        print(f"{mark}  {c['name']:<12} {c['detail']}")
    print("=" * 46)
    if all(c["ok"] for c in checks):
        print("JARVIS ONLINE")
    else:
        print("JARVIS ONLINE (warnings above - optional components degraded)")
    print("=" * 46 + "\n")
    return checks
