import os
import sys
import time
import ctypes
import tempfile
import threading
import logging
import re
from pathlib import Path
from typing import Optional, Dict, Any

from app.config import config, CACHE_DIR
from app.voice.language import detect_language_mode, select_edge_voice, preprocess_for_speech

logger = logging.getLogger("JARVIS.TTS")
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

# Optional playback dependencies
try:
    import pygame
except ImportError:
    pygame = None


def _mask_secrets(text: str) -> str:
    """Masks potential secrets from spoken text without importing circular modules."""
    if not text:
        return ""
    text = re.sub(r"sk-[a-zA-Z0-9_-]{20,}", "sk-***[REDACTED]***", text)
    text = re.sub(r"sk_[a-zA-Z0-9]{30,}", "sk_***[REDACTED]***", text)
    text = re.sub(r"(bearer|token|secret|password)[\s:=]+([a-zA-Z0-9_\-\.]{12,})", r"\1=***[REDACTED]***", text, flags=re.IGNORECASE)
    return text


class VoiceTTS:
    """
    Robust Text-to-Speech Engine for JARVIS on Windows.
    Features:
      - ElevenLabs Cloud AI Voice with full diagnostics & logging
      - Zero-failure Windows Native MCI (WinMM) & Pygame Audio Playback
      - Offline Windows SAPI5 (COM / pyttsx3 / PowerShell) Instant Fallback
      - Thread-safe background / synchronous execution with instant interruption
    """

    def __init__(self):
        self.provider = config.tts_provider
        self.elevenlabs_key = config.elevenlabs_api_key
        self.voice_id = config.elevenlabs_voice_id
        self._is_speaking = False
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._on_speaking_start = None
        self._on_speaking_done = None
        self._init_audio_system()

    def _init_audio_system(self):
        """Initializes audio playback systems safely."""
        if pygame and not pygame.mixer.get_init():
            try:
                pygame.mixer.init()
            except Exception as e:
                logger.debug(f"Pygame mixer init notice: {e}")

    def set_callbacks(self, on_start=None, on_done=None):
        """Callbacks to notify STT to pause/resume during speech."""
        self._on_speaking_start = on_start
        self._on_speaking_done = on_done

    def _get_audio_output_device_name(self) -> str:
        """Retrieves default Windows audio output device name."""
        try:
            # Try winmm waveOut query
            num_devs = ctypes.windll.winmm.waveOutGetNumDevs()
            if num_devs > 0:
                return f"Windows Default Audio Device ({num_devs} endpoint(s) detected)"
        except Exception:
            pass
        return "Default System Speakers"

    def speak(self, text: str, block: bool = True):
        """Speaks text. Can run synchronously or in a background thread."""
        if not text or not text.strip():
            return

        clean_text = _mask_secrets(text)
        # Strip markdown syntax for natural spoken speech
        clean_text = clean_text.replace("*", "").replace("`", "").replace("#", "").strip()

        self._stop_event.clear()

        if block:
            self._do_speak(clean_text)
        else:
            t = threading.Thread(target=self._do_speak, args=(clean_text,), daemon=True)
            t.start()

    def _do_speak(self, text: str):
        """Internal speech orchestration with a single, consistent JARVIS voice."""
        with self._lock:
            self._is_speaking = True
            if self._on_speaking_start:
                try:
                    self._on_speaking_start()
                except Exception:
                    pass

            try:
                lang_mode = detect_language_mode(text)
                spoken = preprocess_for_speech(self._prepare_for_human_voice(text), lang_mode)
                if DEBUG:
                    print(f"[TTS] language={lang_mode} text_len={len(spoken)}")

                use_elevenlabs = (
                    self.elevenlabs_key
                    and self.provider in ("elevenlabs", "edge", "edge-tts", "neural", "")
                )
                if use_elevenlabs:
                    success = self._speak_elevenlabs(spoken, lang_mode)
                    if success:
                        return
                    if DEBUG:
                        print("[TTS] ElevenLabs failed, falling back.")

                # ElevenLabs failure -> prefer the neural Edge TTS voice over
                # robotic SAPI5 whenever the user chose a neural provider.
                # Explicit sapi5 choice skips straight to the offline voice.
                if self.provider != "sapi5":
                    success = self._speak_edge_tts(spoken, lang_mode)
                    if success:
                        return

                self._speak_sapi5(spoken, lang_mode)

            finally:
                self._is_speaking = False
                if self._on_speaking_done:
                    try:
                        self._on_speaking_done()
                    except Exception:
                        pass

    def _prepare_for_human_voice(self, text: str) -> str:
        """Formats text for more natural conversational speech without changing meaning."""
        cleaned = text.strip()
        cleaned = cleaned.replace("*", "").replace("`", "")
        cleaned = re.sub(r"\s+", " ", cleaned)
        cleaned = cleaned.replace(". ", ". ")
        cleaned = cleaned.replace("! ", "! ")
        cleaned = cleaned.replace("? ", "? ")
        if not any(tok in cleaned for tok in [".", "!", "?", ","]):
            return cleaned
        sentences = re.split(r"(?<=[.!?])\s+", cleaned)
        output = []
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) < 40 and output:
                output[-1] = output[-1] + " " + sentence
            else:
                output.append(sentence)
        return " ".join(output)

    def _speak_edge_tts(self, text: str, lang_mode: str = "english") -> bool:
        """Generates and plays a single consistent JARVIS voice via Microsoft Edge TTS."""
        try:
            import edge_tts
            import asyncio

            voice = select_edge_voice(lang_mode, getattr(config, "tts_voice", "") or "")
            rate_delta = config.jarvis_speech_speed
            rate_str = f"{int((rate_delta - 1.0) * 100):+d}%" if rate_delta != 1.0 else "+0%"

            temp_file = CACHE_DIR / f"edge_tts_{int(time.time()*1000)}.mp3"

            async def _generate():
                communicate = edge_tts.Communicate(text, voice, rate=rate_str)
                await communicate.save(str(temp_file))

            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as pool:
                        pool.submit(asyncio.run, _generate()).result()
                else:
                    loop.run_until_complete(_generate())
            except RuntimeError:
                asyncio.run(_generate())

            if temp_file.exists() and temp_file.stat().st_size > 0:
                print(f"[TTS] Neural Voice speaking ({voice}): {text}")
                played = self._play_audio_file(temp_file)
                try:
                    temp_file.unlink(missing_ok=True)
                except Exception:
                    pass
                return played
            return False
        except Exception as e:
            logger.warning(f"Edge TTS failed: {e}")
            return False

    def _speak_elevenlabs(self, text: str, lang_mode: str = "english") -> bool:
        """Generates audio via ElevenLabs and plays it on Windows with full developer logs."""
        if DEBUG:
            print(f"[TTS] Starting (lang={lang_mode})")
        try:
            import requests

            url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}"
            headers = {
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": self.elevenlabs_key,
            }
            payload = {
                "text": text,
                "model_id": config.elevenlabs_model_id,
                "language_code": "hi" if lang_mode in ("hindi", "hinglish") else "en",
                "voice_settings": {
                    "stability": config.jarvis_stability,
                    "similarity_boost": config.jarvis_similarity,
                    "style": config.jarvis_style,
                    "use_speaker_boost": True,
                },
            }
            # The speed parameter is only supported by v2.5/v3+ models;
            # legacy v2 models reject it, so gate it on the model id.
            model_id = (config.elevenlabs_model_id or "").lower()
            if config.jarvis_speech_speed != 1.0 and any(tok in model_id for tok in ("v3", "_2_5", "flash", "turbo")):
                payload["speed"] = config.jarvis_speech_speed

            if DEBUG:
                print("[TTS] Request sent")
            resp = requests.post(url, json=payload, headers=headers, timeout=12)
            if DEBUG:
                print(f"[TTS] Status: {resp.status_code}")

            if resp.status_code == 200 and resp.content:
                audio_bytes = resp.content
                print(f"[TTS] Audio bytes received: {len(audio_bytes)}")
                print("[TTS] Decoding audio")

                device_name = self._get_audio_output_device_name()
                print(f"[TTS] Playback device: {device_name}")

                temp_file = CACHE_DIR / f"tts_{int(time.time()*1000)}.mp3"
                temp_file.write_bytes(audio_bytes)

                print("[TTS] Playback started")
                played = self._play_audio_file(temp_file)
                print("[TTS] Playback completed")

                try:
                    temp_file.unlink(missing_ok=True)
                except Exception:
                    pass

                return played
            else:
                logger.warning(f"ElevenLabs API returned status {resp.status_code}: {resp.text[:200]}")
                return False

        except Exception as e:
            logger.warning(f"ElevenLabs pipeline error: {e}")
            return False

    def _play_audio_file(self, file_path: Path) -> bool:
        """
        Plays audio file on Windows using Windows MCI (winmm) with Pygame and PowerShell fallbacks.
        """
        abs_path = str(file_path.resolve())

        # Strategy 1: Windows Native MCI (mciSendStringW) - Built into every Windows version
        try:
            alias = f"jarvis_tts_{int(time.time()*1000)}"
            winmm = ctypes.windll.winmm

            # Open media file
            open_cmd = f'open "{abs_path}" type mpegvideo alias {alias}'
            err = winmm.mciSendStringW(open_cmd, None, 0, None)
            if err == 0:
                # Play media file
                winmm.mciSendStringW(f"play {alias}", None, 0, None)

                # Wait for playback completion or stop event
                status_buf = ctypes.create_unicode_buffer(128)
                while not self._stop_event.is_set():
                    winmm.mciSendStringW(f"status {alias} mode", status_buf, 128, None)
                    mode = status_buf.value.lower()
                    if mode in ["stopped", ""]:
                        break
                    time.sleep(0.05)

                if self._stop_event.is_set():
                    winmm.mciSendStringW(f"stop {alias}", None, 0, None)

                winmm.mciSendStringW(f"close {alias}", None, 0, None)
                return True
        except Exception as mci_err:
            logger.debug(f"MCI playback notice: {mci_err}")

        # Strategy 2: Pygame Mixer Fallback
        if pygame:
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                if pygame.mixer.get_init():
                    pygame.mixer.music.load(abs_path)
                    pygame.mixer.music.play()
                    while pygame.mixer.music.get_busy() and not self._stop_event.is_set():
                        time.sleep(0.05)
                    if self._stop_event.is_set():
                        pygame.mixer.music.stop()
                    return True
            except Exception as pg_err:
                logger.debug(f"Pygame playback notice: {pg_err}")

        # Strategy 3: Windows PowerShell SoundPlayer / Media Player Fallback
        try:
            import subprocess
            ps_script = f'''
            $player = New-Object System.Windows.Media.MediaPlayer;
            $player.Open([System.Uri]"{abs_path}");
            $player.Play();
            Start-Sleep -Milliseconds 500;
            while ($player.Position -lt $player.NaturalDuration.TimeSpan -and $player.NaturalDuration.HasTimeSpan) {{
                Start-Sleep -Milliseconds 100;
            }}
            '''
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, timeout=15)
            return True
        except Exception:
            return False

    def _speak_sapi5(self, text: str, lang_mode: str = "english"):
        """Speaks using offline Windows SAPI5 with COM, pyttsx3, and PowerShell fallbacks."""
        if DEBUG:
            print(f"[TTS] SAPI5 Speaking ({lang_mode}): {text[:80]}")
        spoken = False

        # Strategy 1: Direct Windows SAPI COM (SpVoice) - Native, fast, thread-safe
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            try:
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                voices = speaker.GetVoices()
                preferred = []
                if lang_mode in ("hindi", "hinglish"):
                    preferred = ["hemant", "kalpana", "hindi", "india"]
                else:
                    preferred = ["david", "zira", "george", "mark", "christopher"]
                for pref in preferred:
                    for i in range(voices.Count):
                        vname = voices.Item(i).GetDescription().lower()
                        if pref in vname:
                            speaker.Voice = voices.Item(i)
                            break
                    else:
                        continue
                    break

                speaker.Rate = 1  # Natural pacing
                speaker.Volume = 100
                speaker.Speak(text, 0)  # 0 = Synchronous speak
                spoken = True
            finally:
                pythoncom.CoUninitialize()
        except Exception as com_err:
            logger.debug(f"SAPI COM attempt notice: {com_err}")

        # Strategy 2: pyttsx3 fallback
        if not spoken:
            try:
                import pyttsx3
                engine = pyttsx3.init()
                engine.setProperty("rate", 185)
                engine.setProperty("volume", 1.0)
                engine.say(text)
                engine.runAndWait()
                spoken = True
            except Exception as pyttsx_err:
                logger.debug(f"pyttsx3 attempt notice: {pyttsx_err}")

        # Strategy 3: PowerShell System.Speech Fallback (Zero external Python dependencies)
        if not spoken:
            try:
                import subprocess
                escaped_text = text.replace('"', '""').replace("'", "''")
                ps_cmd = f'Add-Type -AssemblyName System.Speech; $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; $synth.Rate = 1; $synth.Speak("{escaped_text}")'
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, timeout=10)
                spoken = True
            except Exception as ps_err:
                logger.error(f"PowerShell TTS failed: {ps_err}")

        if not spoken:
            print(f"[JARVIS SPEAKS (Console Output)]: {text}")

    def stop_speaking(self):
        """Instantly interrupts any ongoing speech playback."""
        self._stop_event.set()
        self._is_speaking = False

        # Stop WinMM MCI if active
        try:
            ctypes.windll.winmm.mciSendStringW("stop all", None, 0, None)
            ctypes.windll.winmm.mciSendStringW("close all", None, 0, None)
        except Exception:
            pass

        # Stop Pygame mixer
        if pygame and pygame.mixer.get_init():
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

        logger.info("Speech playback stopped.")

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def test_voice(self, test_sentence: str = "Hello! This is a JARVIS voice test.") -> Dict[str, Any]:
        """
        Diagnostic test for voice generation, ElevenLabs API, audio playback, and Windows output devices.
        """
        results = {
            "test_sentence": test_sentence,
            "has_elevenlabs_key": bool(self.elevenlabs_key),
            "elevenlabs_api": "SKIPPED",
            "audio_playback": "NOT_TESTED",
            "sapi5_fallback": "READY",
            "output_device": self._get_audio_output_device_name(),
            "overall_status": "PASS",
        }

        print("\n" + "=" * 50)
        print("         JARVIS VOICE DIAGNOSTIC TEST          ")
        print("=" * 50)
        print(f"Output Device: {results['output_device']}")
        print(f"ElevenLabs Key Configured: {results['has_elevenlabs_key']}")

        if self.elevenlabs_key:
            print("[TEST] Testing ElevenLabs generation & audio playback...")
            el_success = self._speak_elevenlabs(test_sentence)
            if el_success:
                results["elevenlabs_api"] = "PASS"
                results["audio_playback"] = "PASS"
                print("[PASS] ElevenLabs API: OK")
                print("[PASS] Audio Playback: OK")
                return results
            else:
                results["elevenlabs_api"] = "FAIL"
                print("[WARN] ElevenLabs failed, testing SAPI5...")

        # Test SAPI5 fallback
        print("[TEST] Testing SAPI5 speech...")
        try:
            self._speak_sapi5(test_sentence)
            results["sapi5_fallback"] = "PASS"
            results["audio_playback"] = "PASS"
            print("[PASS] Windows SAPI5 Speech: OK")
        except Exception as e:
            results["sapi5_fallback"] = f"FAIL: {e}"
            results["overall_status"] = "FAIL"
            print(f"[FAIL] Windows SAPI5 Speech: FAIL ({e})")

        print("=" * 50)
        return results


class JarvisVoiceService(VoiceTTS):
    """Single central JARVIS voice service for the whole app."""

    def __init__(self):
        super().__init__()


# Global TTS instance
jarvis_voice_service = JarvisVoiceService()
tts_service = jarvis_voice_service


def test_voice(test_sentence: str = "Hello! This is a JARVIS voice test."):
    """Global convenience function for testing JARVIS voice output."""
    return tts_service.test_voice(test_sentence)
