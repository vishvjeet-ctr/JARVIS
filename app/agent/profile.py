import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger("JARVIS.Profile")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
PROFILE_PATH = DATA_DIR / "user_profile.json"


class UserProfileManager:
    """Manages centralized user identity and assistant configuration."""

    def __init__(self, profile_path: Optional[Path] = None):
        self.profile_path = profile_path or PROFILE_PATH
        self._profile: Dict[str, Any] = self._load_profile()

    def _load_profile(self) -> Dict[str, Any]:
        """Loads user profile from JSON file or provides robust defaults."""
        default_profile = {
            "user": {
                "name": "User",
                "title": "",
                "preferred_language": "Hinglish",
                "preferred_response_style": "concise",
            },
            "assistant": {
                "name": "JARVIS",
            },
        }

        if self.profile_path.exists():
            try:
                with open(self.profile_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict) and "user" in loaded:
                        return loaded
            except Exception as e:
                logger.warning(f"Failed to read profile file at {self.profile_path} ({e}), using default profile.")

        # Ensure directory exists and write default if missing
        try:
            self.profile_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.profile_path, "w", encoding="utf-8") as f:
                json.dump(default_profile, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.debug(f"Could not persist default profile: {e}")

        return default_profile

    @property
    def user_name(self) -> str:
        return self._profile.get("user", {}).get("name", "User")

    @property
    def user_title(self) -> str:
        return self._profile.get("user", {}).get("title", "sir")

    @property
    def assistant_name(self) -> str:
        return self._profile.get("assistant", {}).get("name", "JARVIS")

    @property
    def preferred_language(self) -> str:
        return self._profile.get("user", {}).get("preferred_language", "Hinglish")

    def get_full_profile(self) -> Dict[str, Any]:
        return self._profile

    def update_profile(self, user_updates: Optional[Dict[str, Any]] = None, assistant_updates: Optional[Dict[str, Any]] = None):
        if user_updates:
            self._profile.setdefault("user", {}).update(user_updates)
        if assistant_updates:
            self._profile.setdefault("assistant", {}).update(assistant_updates)

        try:
            with open(self.profile_path, "w", encoding="utf-8") as f:
                json.dump(self._profile, f, indent=2, ensure_ascii=False)
            logger.info("User profile updated and saved.")
        except Exception as e:
            logger.error(f"Error saving profile: {e}")

    def get_system_prompt_context(self) -> str:
        """Returns trusted user identity context for LLM prompt."""
        return (
            f"Trusted User Profile:\n"
            f"- User Name: {self.user_name}\n"
            f"- User Title: {self.user_title}\n"
            f"- Preferred Language: {self.preferred_language}\n"
            f"- Assistant Name: {self.assistant_name}\n"
            f"- Rule: You already know the user's name is {self.user_name}. Never ask the user for their name."
        )


# Global singleton
profile_manager = UserProfileManager()
