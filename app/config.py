import os
import json
from pathlib import Path
from dataclasses import dataclass
from dotenv import load_dotenv

# Base paths
BASE_DIR = Path(__file__).resolve().parent.parent
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)
CACHE_DIR = BASE_DIR / "cache"
CACHE_DIR.mkdir(exist_ok=True)
SCREENSHOTS_DIR = BASE_DIR / "screenshots"
SCREENSHOTS_DIR.mkdir(exist_ok=True)
DATA_DIR = BASE_DIR / "data"
PROFILE_PATH = DATA_DIR / "user_profile.json"

# Load .env file
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)


def _load_profile_defaults():
    if PROFILE_PATH.exists():
        try:
            with open(PROFILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                u = data.get("user", {})
                a = data.get("assistant", {})
                return u.get("name", "User"), u.get("title", ""), a.get("name", "JARVIS")
        except Exception:
            pass
    return "User", "", "JARVIS"


_default_user_name, _default_user_title, _default_asst_name = _load_profile_defaults()


@dataclass
class JarvisConfig:
    # User Profile & Identity (backed by data/user_profile.json)
    user_name: str = os.getenv("USER_NAME", "").strip() or _default_user_name
    user_title: str = _default_user_title
    assistant_name: str = _default_asst_name
    theme_accent: str = os.getenv("THEME_ACCENT", "amber").lower()  # amber | cyan | blue | purple | green

    # Brain / LLM
    llm_provider: str = os.getenv("LLM_PROVIDER", "antigravity").lower()
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    # OpenRouter gateway (primary when key is present)
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "")
    openrouter_model: str = os.getenv("OPENROUTER_MODEL", "openrouter/auto")
    openrouter_base_url: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    # Have OpenRouter also craft the final natural spoken sentence after a
    # successful tool execution (extra latency; disable for pure offline mode)
    llm_final_response: bool = os.getenv("LLM_FINAL_RESPONSE", "true").lower() == "true"

    # Voice STT
    stt_provider: str = os.getenv("STT_PROVIDER", "google").lower()
    stt_language: str = os.getenv("STT_LANGUAGE", "en-US")
    microphone_device: str = os.getenv("MICROPHONE_DEVICE", "")

    # Voice TTS
    tts_provider: str = os.getenv("TTS_PROVIDER", "sapi5").lower()
    tts_voice: str = os.getenv("TTS_VOICE", "en-US-ChristopherNeural")
    elevenlabs_api_key: str = os.getenv("ELEVENLABS_API_KEY", "")
    elevenlabs_voice_id: str = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
    elevenlabs_model_id: str = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2")
    jarvis_speech_speed: float = float(os.getenv("JARVIS_SPEECH_SPEED", "1.0"))
    jarvis_stability: float = float(os.getenv("JARVIS_STABILITY", "0.55"))
    jarvis_similarity: float = float(os.getenv("JARVIS_SIMILARITY", "0.75"))
    jarvis_style: float = float(os.getenv("JARVIS_STYLE", "0.35"))

    # Search
    search_provider: str = os.getenv("SEARCH_PROVIDER", "duckduckgo").lower()
    search_api_key: str = os.getenv("SEARCH_API_KEY", "")
    search_api_url: str = os.getenv("SEARCH_API_URL", "")

    # Local personal activity memory. The database never leaves this machine
    # unless a future, explicitly configured backup feature is enabled.
    activity_memory_db_path: Path = Path(os.getenv("ACTIVITY_MEMORY_DB_PATH", str(DATA_DIR / "jarvis_memory.db")))
    memory_mode: str = os.getenv("MEMORY_MODE", "metadata").lower()  # metadata | summary | full
    memory_retention_days: str = os.getenv("MEMORY_RETENTION_DAYS", "90")  # 7 | 30 | 90 | 365 | unlimited

    # Filesystem commands are intentionally scoped to common user folders by
    # default; JARVIS never starts by crawling the entire C: drive.
    default_folder_location: str = os.getenv("JARVIS_DEFAULT_FOLDER_LOCATION", "Desktop")
    filesystem_search_timeout: float = float(os.getenv("FILESYSTEM_SEARCH_TIMEOUT", "6"))

    # Email
    email_provider: str = os.getenv("EMAIL_PROVIDER", "smtp").lower()
    gmail_client_id: str = os.getenv("GMAIL_CLIENT_ID", "")
    gmail_client_secret: str = os.getenv("GMAIL_CLIENT_SECRET", "")
    gmail_refresh_token: str = os.getenv("GMAIL_REFRESH_TOKEN", "")
    smtp_server: str = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")

    # Wake word and Interaction
    wake_word: str = os.getenv("WAKE_WORD", "jarvis").lower()
    wake_word_sensitivity: float = float(os.getenv("WAKE_WORD_SENSITIVITY", "0.7"))
    conversation_timeout: float = float(os.getenv("CONVERSATION_TIMEOUT", "15.0"))
    speak_startup_message: bool = os.getenv("SPEAK_STARTUP_MESSAGE", "true").lower() == "true"
    startup_greeting: str = os.getenv("STARTUP_GREETING", "JARVIS online. All systems functional.")
    wake_greeting: str = os.getenv("WAKE_GREETING", "Hello! Main JARVIS hoon, aapki kaise madad kar sakta hoon?")
    sleep_message: str = os.getenv("SLEEP_MESSAGE", "Standing by. Awaaz lage to main haazir hoon.")
    search_interim_message: str = os.getenv("SEARCH_INTERIM_MESSAGE", "Ji, main abhi Google par search karke batata hoon.")

    # Execution limits & safety
    action_timeout: int = int(os.getenv("ACTION_TIMEOUT", "15"))
    max_tool_retries: int = int(os.getenv("MAX_TOOL_RETRIES", "2"))
    whatsapp_search_timeout: int = int(os.getenv("WHATSAPP_SEARCH_TIMEOUT", "15"))
    whatsapp_send_timeout: int = int(os.getenv("WHATSAPP_SEND_TIMEOUT", "15"))
    whatsapp_chat_open_timeout: int = int(os.getenv("WHATSAPP_CHAT_OPEN_TIMEOUT", "10"))
    task_timeout: int = int(os.getenv("TASK_TIMEOUT", "30"))
    require_confirmation_for_dangerous: bool = (
        os.getenv("REQUIRE_CONFIRMATION_FOR_DANGEROUS", "true").lower() == "true"
    )
    headless_browser: bool = os.getenv("HEADLESS_BROWSER", "false").lower() == "true"
    debug: bool = os.getenv("DEBUG", "false").lower() == "true"

    def mask_secret(self, val: str) -> str:
        if not val:
            return "<none>"
        if len(val) <= 6:
            return "***"
        return f"{val[:3]}...{val[-3:]}"

    def safe_summary(self) -> dict:
        return {
            "user_name": self.user_name,
            "theme_accent": self.theme_accent,
            "llm_provider": self.llm_provider,
            "openai_model": self.openai_model,
            "stt_provider": self.stt_provider,
            "tts_provider": self.tts_provider,
            "search_provider": self.search_provider,
            "wake_word": self.wake_word,
            "conversation_timeout": self.conversation_timeout,
            "action_timeout": self.action_timeout,
            "has_elevenlabs": bool(self.elevenlabs_api_key),
            "has_openai": bool(self.openai_api_key),
            "has_gemini": bool(self.gemini_api_key),
            "has_openrouter": bool(self.openrouter_api_key),
            "openrouter_model": self.openrouter_model,
            "memory_mode": self.memory_mode,
            "memory_retention_days": self.memory_retention_days,
            "default_folder_location": self.default_folder_location,
        }


# Global config instance
config = JarvisConfig()
