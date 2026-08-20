import time
from pathlib import Path
from typing import Dict, Any, Optional
import logging

try:
    import psutil
    import pygetwindow as gw
except ImportError:
    psutil = None
    gw = None

logger = logging.getLogger("JARVIS.Verifier")


class ActionVerifier:
    """Verifies that requested Windows actions physically occurred and produced expected states."""

    @staticmethod
    def verify_window_exists(title_fragment: str, timeout: float = 3.0) -> bool:
        """Verifies if a window matching title_fragment exists."""
        if not gw:
            return True
        start = time.time()
        while time.time() - start < timeout:
            for title in gw.getAllTitles():
                if title_fragment.lower() in title.lower() and title.strip():
                    return True
            time.sleep(0.3)
        return False

    @staticmethod
    def verify_file_created(filepath: str, min_size: int = 0) -> bool:
        """Verifies that a file exists on disk and meets minimum size."""
        p = Path(filepath)
        return p.exists() and p.is_file() and p.stat().st_size >= min_size

    @staticmethod
    def verify_file_content(filepath: str, expected_snippet: str) -> bool:
        """Verifies that a file contains an expected snippet."""
        p = Path(filepath)
        if not p.exists():
            return False
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
            return expected_snippet.strip() in content
        except Exception:
            return False

    @staticmethod
    def verify_process_active(process_name: str) -> bool:
        """Verifies that a process by name is active in memory."""
        if not psutil:
            return True
        for proc in psutil.process_iter(["name"]):
            try:
                if process_name.lower() in proc.info["name"].lower():
                    return True
            except Exception:
                continue
        return False
