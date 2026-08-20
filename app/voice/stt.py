import time
import re
import logging
import threading
from typing import Optional, Callable
from app.config import config
from app.voice.wakeword import WakeWordDetector
from app.voice.tts import tts_service

logger = logging.getLogger("JARVIS.STT")

try:
    import speech_recognition as sr
except ImportError:
    sr = None

# Common transcription fixes for Windows, Tech, and Hindi/Hinglish commands
TRANSCRIPTION_FIXES = [
    (r"\b(what\s*sap|what\s*sapp|whatsap|wattsapp|whatapp|what\s*app|wats\s*app|watsapp|watssap|watsap)\b", "WhatsApp"),
    (r"\b(note\s*pad|notpad|notepd)\b", "Notepad"),
    (r"\b(vs\s*code|v\s+s\s+code|vis\s*code|vscod)\b", "VS Code"),
    (r"\b(you\s*tube|u\s*tube)\b", "YouTube"),
    (r"\b(git\s*hub)\b", "GitHub"),
    (r"\b(g\s*mail)\b", "Gmail"),
    (r"\b(chat\s*gpt|chat\s+g\s+p\s+t)\b", "ChatGPT"),
    (r"\b(power\s*shell)\b", "PowerShell"),
    (r"\b(wake\s*up\s*jarvis|wake\s*up\s*jervis)\b", "Wake up Jarvis"),
    (r"\b(chrome\s+kholo|chrom\s+kholo)\b", "Chrome kholo"),
    (r"\b(mera\s+nam|mera\s+name)\b", "mera naam"),
    (r"\b(pradhanmantri|pradhan\s+mantri)\b", "pradhan mantri"),
]


class VoiceSTT:
    """Speech-to-Text service with continuous listening, wake phrase gating, and TTS-loopback prevention."""

    def __init__(self, on_command_detected: Optional[Callable[[str], None]] = None):
        self.provider = config.stt_provider
        self.language = config.stt_language
        self.on_command_detected = on_command_detected
        self.wake_detector = WakeWordDetector(config.wake_word)

        self._recognizer = sr.Recognizer() if sr else None
        self._microphone = None
        self._stop_listening_fn = None
        self._is_listening = False
        self._in_conversation_until = 0.0
        self._paused_for_tts = False
        self.current_amplitude = 0.0  # 0.0 to 1.0 for audio-reactive UI

        if self._recognizer:
            self._recognizer.energy_threshold = 300
            self._recognizer.dynamic_energy_threshold = True
            self._recognizer.pause_threshold = 0.8
            self._init_microphone()

        # Connect TTS lifecycle callbacks to prevent audio feedback loop
        tts_service.set_callbacks(
            on_start=self.pause_for_tts,
            on_done=lambda: self.resume_after_tts(delay=0.5),
        )

    def _init_microphone(self):
        """Initializes the active microphone input."""
        if not sr:
            return
        try:
            device_index = None
            if config.microphone_device:
                for idx, name in enumerate(sr.Microphone.list_microphone_names()):
                    if config.microphone_device.lower() in name.lower():
                        device_index = idx
                        break

            self._microphone = sr.Microphone(device_index=device_index)
            with self._microphone as source:
                self._recognizer.adjust_for_ambient_noise(source, duration=0.5)
            logger.info("Microphone initialized and calibrated.")
        except Exception as e:
            logger.error(f"Microphone initialization error: {e}")
            self._microphone = None

    def pause_for_tts(self):
        """Pauses STT processing while JARVIS is speaking."""
        self._paused_for_tts = True
        logger.debug("[STT] Paused for TTS speech.")

    def resume_after_tts(self, delay: float = 0.5):
        """Resumes STT processing after TTS finishes with a short cooldown delay."""
        def _unpause():
            time.sleep(delay)
            self._paused_for_tts = False
            logger.debug("[STT] Resumed after TTS playback.")
        threading.Thread(target=_unpause, daemon=True).start()

    def post_process_transcription(self, text: str) -> str:
        """Fixes common phonetic transcription errors."""
        cleaned = text.strip()
        for pattern, replacement in TRANSCRIPTION_FIXES:
            cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
        return cleaned

    def listen_once(self, timeout: float = 5.0, phrase_time_limit: float = 8.0) -> Optional[str]:
        """Performs a single synchronous voice listening pass."""
        if not self._recognizer or not self._microphone:
            return None

        try:
            with self._microphone as source:
                audio = self._recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
                raw_text = self._recognize_audio(audio)
                if raw_text:
                    return self.post_process_transcription(raw_text)
        except sr.WaitTimeoutError:
            return None
        except Exception as e:
            logger.debug(f"Listen error: {e}")
            return None
        return None

    def _recognize_audio(self, audio) -> Optional[str]:
        """Translates audio to text using configured provider."""
        try:
            if self.provider == "openai" and config.openai_api_key:
                from openai import OpenAI
                import io
                client = OpenAI(api_key=config.openai_api_key)
                wav_data = audio.get_wav_data()
                wav_file = io.BytesIO(wav_data)
                wav_file.name = "speech.wav"
                transcript = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=wav_file,
                    language=self.language[:2],
                )
                return transcript.text
            else:
                return self._recognizer.recognize_google(audio, language=self.language)
        except Exception as e:
            logger.debug(f"Audio recognition error: {e}")
            return None

    def start_background_listening(self, callback: Callable[[str], None]):
        """Starts continuous non-blocking background microphone listening."""
        if not self._recognizer or not self._microphone:
            logger.warning("Microphone not available for background listening.")
            return

        self.on_command_detected = callback
        self._is_listening = True

        def async_command(cmd):
            threading.Thread(target=self.on_command_detected, args=(cmd,), daemon=True).start()

        def audio_callback(recognizer, audio):
            if not self._is_listening:
                return

            try:
                raw_text = self._recognize_audio(audio)
                if not raw_text:
                    return

                text = self.post_process_transcription(raw_text)
                logger.info(f"Heard audio: '{text}'")

                # Allow voice interruption (stop / cancel) even during TTS
                if any(w in text.lower() for w in ["stop", "quiet", "cancel", "abort", "ruk jao"]):
                    if tts_service.is_speaking:
                        tts_service.stop_speaking()
                    async_command("stop")
                    return

                # If TTS was speaking and not a stop command, discard to avoid self-hearing
                if self._paused_for_tts or tts_service.is_speaking:
                    logger.debug("[STT] Ignored voice input heard during assistant speech playback.")
                    return

                # Check Sleep phrases
                if self.wake_detector.check_sleep_phrase(text):
                    self._in_conversation_until = 0.0
                    async_command("sleep jarvis")
                    return

                # Check Wake Word or Conversational Window or Direct Action Commands
                is_wake, command = self.wake_detector.check_wake_word(text)
                in_window = time.time() < self._in_conversation_until

                # Check if text contains high-intent action keywords (so user doesn't strictly have to say wake word first)
                has_direct_action = any(kw in text.lower().split() for kw in [
                    "open", "kholo", "search", "batao", "write", "likho", "send", "bhejo",
                    "close", "band", "chrome", "notepad", "whatsapp", "python", "code", "vscode",
                    "vs", "run", "hello", "weather", "news", "apology", "crash", "stop", "who", "what"
                ])

                if is_wake:
                    self._in_conversation_until = time.time() + config.conversation_timeout
                    if command and command.strip():
                        async_command(command)
                    else:
                        async_command("Wake up Jarvis")
                elif (in_window or has_direct_action) and text.strip():
                    self._in_conversation_until = time.time() + config.conversation_timeout
                    async_command(text)
                else:
                    logger.debug(f"Audio ignored (waiting for wake word): '{text}'")

            except Exception as e:
                logger.error(f"Error processing background audio: {e}")

        self._stop_listening_fn = self._recognizer.listen_in_background(
            self._microphone,
            audio_callback,
            phrase_time_limit=10,
        )
        logger.info("Continuous background voice listening started.")

    def stop_background_listening(self):
        """Stops background microphone listening."""
        self._is_listening = False
        if self._stop_listening_fn:
            self._stop_listening_fn(wait_for_stop=False)
            self._stop_listening_fn = None
        logger.info("Voice listening stopped.")

    def refresh_conversation_window(self):
        """Extends hands-free conversation window timeout."""
        self._in_conversation_until = time.time() + config.conversation_timeout


# Global STT instance
stt_service = VoiceSTT()
