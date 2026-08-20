import time
import threading
import logging
import os
from pathlib import Path
from typing import Optional
from app.config import config
from app.agent.agent import JarvisAgent
from app.voice.stt import stt_service
from app.voice.tts import tts_service
from app.memory.activity import activity_memory

try:
    import webview
except ImportError:
    webview = None

logger = logging.getLogger("JARVIS.GUI")


class WebViewApi:
    """Python-Javascript Bridge API. Only expose methods — never native window/agent objects."""

    def __init__(self, gui: "JarvisGUI"):
        self._gui = gui

    def on_ui_ready(self):
        """Called by JS when DOM is loaded."""
        window = self._gui.window
        if window:
            window.evaluate_js(f"setTheme('{config.theme_accent}')")
            logger.info("Web UI ready and theme applied.")

    def submit_command(self, text: str):
        """Called by JS when user types a command."""
        logger.info(f"UI Command Received: {text}")
        threading.Thread(target=self._gui.agent.process_command, args=(text,), daemon=True).start()

    def get_recent_activity(self):
        """Return a compact local-only activity feed for the optional HUD panel."""
        events = activity_memory.recent_events(limit=8)
        return [
            {
                "type": event.get("event_type"),
                "title": event.get("title") or event.get("domain") or event.get("application") or event.get("project_name") or event.get("contact_name") or "Activity",
                "timestamp": event.get("created_at"),
            }
            for event in events
        ]


class JarvisGUI:
    """Futuristic Web-based Sci-Fi Desktop HUD for JARVIS."""

    def __init__(self, agent: JarvisAgent):
        self.agent = agent
        self.window = None
        self.api = WebViewApi(self)
        self._running = False
        self.last_spoken_text = 'Listening for "Wake up JARVIS"...'

        # Attach agent status callback
        self.agent.on_status_change = self.update_status

    def update_status(self, status: str, detail: str = ""):
        """Pushes state changes from Python Agent to the Web UI."""
        if not self.window:
            return

        text = self.last_spoken_text
        if status == "STANDBY":
            text = 'Listening for "Wake up JARVIS"...'
            self.last_spoken_text = text
        elif status == "THINKING":
            text = f"Thinking: {detail}" if detail else "Processing..."
        elif status == "ERROR":
            text = f"Notice: {detail}" if detail else "An error occurred."
            self.last_spoken_text = text
        elif status == "SPEAKING":
            text = detail if detail else "Speaking..."
            self.last_spoken_text = text
        elif status == "EXECUTING":
            text = f"Executing: {detail}" if detail else "Executing task..."
        elif status == "SEARCHING":
            text = f"Searching Web: {detail}" if detail else "Searching web..."
        elif status == "LISTENING":
            # Keep the last spoken reply on screen so the user can read it!
            text = self.last_spoken_text

        # Escape strings for safe JS evaluation
        import json
        s_json = json.dumps(status)
        t_json = json.dumps(text)
        d_json = json.dumps(detail)

        js_code = f'updateState({s_json}, {t_json}, {d_json});'

        try:
            if self.window and self._running:
                self.window.evaluate_js(js_code)
        except RecursionError:
            logger.error("UI update skipped: pywebview recursion error")
        except Exception as e:
            logger.debug(f"Failed to push status to UI: {e}")

    def _audio_visualizer_loop(self):
        """Polls audio amplitude to animate the AI core waveform."""
        while self._running:
            time.sleep(0.05)  # 20 FPS updates
            if not self.window:
                continue
                
            amp = 0.0
            # If JARVIS is speaking, use TTS amplitude simulation
            if tts_service.is_speaking:
                import random
                amp = random.uniform(0.3, 0.9)
            elif stt_service._is_listening:
                # Get mic amplitude if possible (fallback to random if not fully implemented)
                amp = stt_service.current_amplitude
                if amp < 0.01 and self.agent.status == "LISTENING":
                    import random
                    amp = random.uniform(0.1, 0.4) # slight pulse
            
            if amp > 0.0:
                try:
                    self.window.evaluate_js(f'updateAmplitude({amp});')
                except Exception:
                    pass

    def run(self):
        """Runs the PyWebView event loop."""
        if not webview:
            logger.error("pywebview is not installed. Please run: pip install pywebview")
            return

        ui_dir = Path(__file__).resolve().parent
        html_file = ui_dir / "index.html"
        
        if not html_file.exists():
            logger.error(f"UI file not found: {html_file}")
            return

        self._running = True

        self.window = webview.create_window(
            title='JARVIS — Futuristic AI Assistant',
            url=str(html_file),
            js_api=self.api,
            width=850,
            height=650,
            background_color='#050508',
            frameless=False
        )

        # Start visualizer thread
        threading.Thread(target=self._audio_visualizer_loop, daemon=True).start()

        # Start webview blocking event loop
        webview.start(debug=False)
        self._running = False
