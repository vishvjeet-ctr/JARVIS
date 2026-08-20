"""Verified WhatsApp Desktop automation using Windows UI Automation.

WhatsApp Desktop is Chromium based on this installation. Its actual chat UI is
hosted in a ``Chrome_WidgetWin_1`` window, not the ``WhatsApp.Root`` process
window. This module attaches to that content window and uses its accessibility
tree instead of screen coordinates or a blind Enter keypress.
"""

import difflib
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("JARVIS.WhatsAppUI")
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

CHAT_OPEN_TIMEOUT = float(os.getenv("WHATSAPP_CHAT_OPEN_TIMEOUT", "10"))
SEARCH_TIMEOUT = float(os.getenv("WHATSAPP_SEARCH_TIMEOUT", "15"))
SEND_TIMEOUT = float(os.getenv("WHATSAPP_SEND_TIMEOUT", "15"))
POLL_INTERVAL = 0.20


def _log(message: str) -> None:
    if DEBUG:
        print(f"[WHATSAPP] {message}")
    logger.debug("[WHATSAPP] %s", message)


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (value or "").casefold())).strip()


def _safe_text(element: Any) -> str:
    try:
        return (element.window_text() or "").strip()
    except Exception:
        return ""


@dataclass
class SearchResult:
    """One visible result row returned by WhatsApp's search UI."""

    name: str
    element: Any
    raw_text: str


class WhatsAppDesktopUI:
    """Controls WhatsApp through its real Windows accessibility elements."""

    SEARCH_LABELS = (
        "Search or start a new chat",
        "Search input textbox",
        "Search contacts",
        "Search",
    )
    COMPOSER_LABELS = ("Type a message", "Message")

    def __init__(self) -> None:
        self.app = None
        self.window = None
        self._send_keys = None
        self._search_edit = None
        self._composer = None
        self._result_cache: Dict[str, SearchResult] = {}
        self.current_chat: Optional[str] = None

    @staticmethod
    def _activate_window(handle: int) -> None:
        """Bring the selected WhatsApp window to the foreground safely.

        Windows may keep a URI-launched app on an off-screen/background surface.
        UIA can still read that surface, but keyboard input would then be sent to
        another application. Attaching the input queues briefly is the standard
        Win32 way to activate the window without screen-coordinate clicks.
        """
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            foreground = user32.GetForegroundWindow()
            current_thread = kernel32.GetCurrentThreadId()
            foreground_pid = wintypes.DWORD()
            target_pid = wintypes.DWORD()
            foreground_thread = user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_pid))
            target_thread = user32.GetWindowThreadProcessId(handle, ctypes.byref(target_pid))
            user32.AllowSetForegroundWindow(-1)
            if foreground_thread:
                user32.AttachThreadInput(current_thread, foreground_thread, True)
            if target_thread:
                user32.AttachThreadInput(current_thread, target_thread, True)
            user32.ShowWindow(handle, 9)  # SW_RESTORE
            user32.BringWindowToTop(handle)
            user32.SetForegroundWindow(handle)
            if target_thread:
                user32.AttachThreadInput(current_thread, target_thread, False)
            if foreground_thread:
                user32.AttachThreadInput(current_thread, foreground_thread, False)
        except Exception as exc:
            _log(f"Window activation warning: {exc}")

    def connect(self) -> bool:
        """Attach to WhatsApp's *visible Chromium content window*.

        Current WhatsApp Desktop exposes a title such as ``(96) WhatsApp`` on
        a ``Chrome_WidgetWin_1`` window. The prior title-only UIA lookup missed
        it and made every later action rely on unsafe keyboard fallbacks.
        """
        if self.window:
            try:
                if self.window.exists(timeout=0.1):
                    return True
            except Exception:
                self.window = None

        try:
            from pywinauto import Application, Desktop
            from pywinauto.keyboard import send_keys
        except ImportError:
            _log("ERROR: pywinauto is not installed")
            return False

        self._send_keys = send_keys
        try:
            hosts = []
            for candidate in Desktop(backend="win32").windows():
                title = _safe_text(candidate)
                class_name = getattr(candidate.element_info, "class_name", "") or ""
                if "whatsapp" in title.casefold() and class_name == "Chrome_WidgetWin_1":
                    hosts.append(candidate)

            visible_hosts = [host for host in hosts if host.is_visible()]
            choices = visible_hosts or hosts
            if choices:
                host = max(
                    choices,
                    key=lambda item: max(0, item.rectangle().width()) * max(0, item.rectangle().height()),
                )
                self.app = Application(backend="uia").connect(handle=host.handle)
                self.window = self.app.window(handle=host.handle)
                self._activate_window(host.handle)
                _log(f"Connected to WhatsApp content window: {_safe_text(host)}")
                return True

            # Compatibility with non-Chromium WhatsApp Desktop builds.
            self.app = Application(backend="uia").connect(title_re=".*WhatsApp.*", timeout=1)
            self.window = self.app.window(title_re=".*WhatsApp.*")
            _log("Connected to legacy WhatsApp UIA window")
            return True
        except Exception as exc:
            _log(f"ERROR: UIA connect failed: {exc}")
            self.window = None
            return False

    def _first_control(self, labels: Tuple[str, ...], control_types: Tuple[str, ...]):
        if not self.window:
            return None
        for label in labels:
            for control_type in control_types:
                try:
                    candidate = self.window.child_window(title=label, control_type=control_type)
                    if candidate.exists(timeout=0.25):
                        return candidate
                except Exception:
                    continue
        # Exact labels vary by WhatsApp release. Scan a bounded semantic tree.
        try:
            for candidate in self.window.descendants()[:450]:
                if getattr(candidate.element_info, "control_type", "") not in control_types:
                    continue
                text = _safe_text(candidate).casefold()
                if any(label.casefold() in text for label in labels):
                    return candidate
        except Exception as exc:
            _log(f"Control scan failed: {exc}")
        return None

    def _find_search_edit(self):
        """Find the left-pane search edit even after it contains a query.

        Chromium changes the accessible name from ``Search or start a new
        chat`` to the typed text (for example, ``Gokul``).  The previous code
        then lost the element on a retry.  Position within the WhatsApp window
        is stable and is used only as an accessibility-tree discriminator, not
        as a screen-click coordinate.
        """
        named = self._first_control(self.SEARCH_LABELS, ("Edit",))
        if named:
            return named
        if not self.window:
            return None
        try:
            window_rect = self.window.rectangle()
            candidates = []
            for item in self.window.descendants(control_type="Edit"):
                rect = item.rectangle()
                relative_left = rect.left - window_rect.left
                relative_top = rect.top - window_rect.top
                if 0 <= relative_left <= int(window_rect.width() * 0.36) and 100 <= relative_top <= 280:
                    candidates.append(item)
            if candidates:
                return min(candidates, key=lambda item: item.rectangle().top)
        except Exception as exc:
            _log(f"Search edit geometry lookup failed: {exc}")
        return None

    def _focus_control(self, control: Any) -> bool:
        if not control:
            return False
        try:
            control.scroll_into_view()
        except Exception:
            pass
        try:
            control.set_focus()
            return True
        except Exception:
            try:
                control.click_input()
                return True
            except Exception as exc:
                _log(f"Focus failed: {exc}")
                return False

    def focus_search_box(self) -> bool:
        """Focus WhatsApp's semantic search Edit; never use browser Ctrl+F."""
        if not self.window and not self.connect():
            return False
        self._search_edit = self._find_search_edit()
        if not self._focus_control(self._search_edit):
            _log("ERROR: Search box not found")
            return False
        _log("Search box focused")
        return True

    def _read_value(self, control: Any) -> str:
        for method in ("get_value", "window_text"):
            try:
                value = getattr(control, method)()
                if value is not None:
                    return str(value)
            except Exception:
                continue
        return ""

    def _paste_text(self, text: str) -> bool:
        """Paste exact text through the focused accessibility control.

        Pasting avoids Chromium/WebView swallowing individual ``send_keys``
        characters and also preserves Hindi and other Unicode message text.
        The user's previous clipboard content is restored immediately after the
        input event is issued.
        """
        if not self._send_keys:
            return False
        try:
            import pyperclip

            previous_clipboard = pyperclip.paste()
            pyperclip.copy(text)
            self._send_keys("^v")
            # Chromium reads clipboard content asynchronously after Ctrl+V.
            # Do not restore the user's clipboard until the app has consumed
            # the copied text; otherwise it can paste the previous clipboard.
            time.sleep(0.75)
            pyperclip.copy(previous_clipboard)
            return True
        except Exception as exc:
            _log(f"Clipboard paste failed: {exc}")
            return False

    def clear_and_type_search(self, query: str) -> bool:
        """Type in the verified search edit and verify that its value changed."""
        if not query.strip() or not self._search_edit or not self._send_keys:
            return False
        if not self._focus_control(self._search_edit):
            return False
        try:
            self._send_keys("^a")
            time.sleep(0.15)
        except Exception as exc:
            _log(f"ERROR: search clearing failed: {exc}")
            return False
        if not self._paste_text(query):
            return False

        target = _normalise(query)
        deadline = time.time() + 3.0
        while time.time() < deadline:
            # Chromium re-creates the search edit element after it receives the
            # query, so the original UIA reference can go stale. Re-locate it
            # every poll instead of trusting the old handle.
            edit = self._find_search_edit() or self._search_edit
            if _normalise(self._read_value(edit)) == target:
                self._result_cache.clear()
                _log(f"Query = {query}")
                return True
            time.sleep(POLL_INTERVAL)
        _log("ERROR: search input value did not update")
        return False

    @staticmethod
    def _name_from_row_text(text: str, query: str) -> str:
        """Extract a display name from a WhatsApp DataItem accessibility label."""
        compact = re.sub(r"\s+", " ", text or "").strip()
        position = compact.casefold().find(query.casefold())
        if position < 0:
            return ""
        tail = compact[position:].strip()
        marker = re.search(
            r"\s+(?:\d{1,2}:\d{2}\s*(?:am|pm)?|today|yesterday|"
            r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
            r"mon|tue|wed|thu|fri|sat|sun)\b",
            tail,
            re.IGNORECASE,
        )
        name = tail[: marker.start()] if marker else tail
        return re.sub(r"\s+", " ", name).strip(" -–—,.")

    def _search_result_rows(self, query: str) -> List[SearchResult]:
        """Read only matching, clickable WhatsApp result rows."""
        if not self.window:
            return []
        rows: List[SearchResult] = []
        query_key = _normalise(query)
        try:
            for item in self.window.descendants(control_type="DataItem"):
                raw_text = _safe_text(item)
                query_position = raw_text.casefold().find(query.casefold())
                leading_text = raw_text[:query_position].strip().casefold() if query_position >= 0 else ""
                # Search also returns message hits such as "Group name ...
                # Gokul is also in this group". Those are not contacts. A
                # result row may only have the contact query at the beginning
                # (apart from an optional unread-count prefix).
                if query_position < 0 or (
                    leading_text and not re.fullmatch(r"\d+\s+unread\s+messages?", leading_text)
                ):
                    continue
                name = self._name_from_row_text(raw_text, query)
                if not name or query_key not in _normalise(name):
                    continue
                if any(marker in name.casefold() for marker in ("http://", "https://", ".com/", ".io/")):
                    continue
                rect = item.rectangle()
                # Nested text nodes are also exposed as DataItems; only the
                # outer row is safely clickable.
                if rect.width() < 160 or rect.height() < 35:
                    continue
                rows.append(SearchResult(name=name, element=item, raw_text=raw_text))
        except Exception as exc:
            _log(f"ERROR: result scan failed: {exc}")

        unique: Dict[str, SearchResult] = {}
        for row in sorted(rows, key=lambda r: (r.element.rectangle().top, -r.element.rectangle().height())):
            key = _normalise(row.name)
            current = unique.get(key)
            if current is None or row.element.rectangle().height() > current.element.rectangle().height():
                unique[key] = row
        return list(unique.values())

    def wait_for_search_results(self, query: str, timeout: float = SEARCH_TIMEOUT) -> Tuple[List[str], bool]:
        """Wait for matching rows, a no-result UI state, or timeout."""
        if not self.window and not self.connect():
            return [], False
        deadline = time.time() + timeout
        no_result_terms = ("no results", "no chats", "no contacts", "couldn't find")
        while time.time() < deadline:
            rows = self._search_result_rows(query)
            if rows:
                self._result_cache = {_normalise(row.name): row for row in rows}
                names = [row.name for row in rows]
                _log(f"Search results loaded: {names[:5]}")
                return names, False
            try:
                visible = " ".join(_safe_text(item) for item in self.window.descendants()[:120]).casefold()
                if any(term in visible for term in no_result_terms):
                    _log("No results detected")
                    return [], True
            except Exception:
                pass
            time.sleep(POLL_INTERVAL)
        _log(f"ERROR: search results timed out for {query}")
        return [], False

    def find_search_result_element(self, contact_name: str):
        """Locate the exact visible candidate that was selected by the user."""
        cached = self._result_cache.get(_normalise(contact_name))
        if cached:
            return cached.element
        rows = self._search_result_rows(contact_name)
        if not rows:
            return None
        target = _normalise(contact_name)
        exact = [row for row in rows if _normalise(row.name) == target]
        if exact:
            _log(f"Candidate found = {exact[0].name}")
            return exact[0].element
        scored = sorted(
            ((difflib.SequenceMatcher(None, target, _normalise(row.name)).ratio(), row) for row in rows),
            key=lambda item: item[0],
            reverse=True,
        )
        if scored and scored[0][0] >= 0.86:
            _log(f"Candidate found = {scored[0][1].name}")
            return scored[0][1].element
        return None

    def click_search_result(self, contact_name: str) -> bool:
        """Activate a confirmed result row; never pick an arbitrary first row."""
        element = self.find_search_result_element(contact_name)
        if not element:
            _log(f"ERROR: Candidate is not visible: {contact_name}")
            return False
        try:
            element.scroll_into_view()
        except Exception:
            pass
        for method in ("click_input", "invoke"):
            try:
                if method == "click_input":
                    element.click_input()
                else:
                    element.invoke()
                _log(f"Click completed via semantic {method}")
                return True
            except Exception as exc:
                _log(f"Semantic {method} failed: {exc}")
        # Keyboard fallback is valid only with the intended row focused.
        if self._focus_control(element) and self._send_keys:
            try:
                self._send_keys("{ENTER}")
                _log("Click completed via focused result + Enter")
                return True
            except Exception as exc:
                _log(f"Focused-result Enter failed: {exc}")
        _log("ERROR: unable to activate selected result")
        return False

    def _chat_header_matches(self, contact_name: str) -> bool:
        """Verify the conversation-pane header contains the requested contact name.

        Uses token-based matching so that:
          - requested="Radhe Shyam", header="Radhe Shyam Hostel"  → PASS
          - requested="Gokul",        header="Gokul"               → PASS
          - requested="Radhe Shyam", header="Rohan Sharma"        → FAIL

        All tokens of the requested name must appear as a contiguous prefix in the
        normalised header text (i.e. the header starts with all requested tokens).
        This tolerates WhatsApp adding a suffix like "Hostel" or "Kumar" after the
        name the user actually asked for.
        """
        if not self.window:
            return False
        target = _normalise(contact_name)
        target_tokens = target.split()
        if not target_tokens:
            return False
        try:
            window_rect = self.window.rectangle()
            chat_left = window_rect.left + int(window_rect.width() * 0.34)
            header_bottom = window_rect.top + min(180, int(window_rect.height() * 0.22))
            for control_type in ("Button", "Text", "Link", "Group"):
                for item in self.window.descendants(control_type=control_type):
                    text = _normalise(_safe_text(item))
                    rect = item.rectangle()
                    if not text or rect.left < chat_left or rect.top > header_bottom:
                        continue
                    text_tokens = text.split()
                    # Check that ALL requested tokens appear at the START of the header
                    if len(text_tokens) >= len(target_tokens) and text_tokens[: len(target_tokens)] == target_tokens:
                        return True
                    # Fallback: fuzzy ratio for short single-word names
                    if len(target_tokens) == 1 and difflib.SequenceMatcher(None, target, text).ratio() >= 0.90:
                        return True
        except Exception as exc:
            _log(f"Header verification scan failed: {exc}")
        return False


    def wait_for_chat_open(self, contact_name: str, timeout: float = CHAT_OPEN_TIMEOUT) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._chat_header_matches(contact_name):
                self.current_chat = contact_name
                _log(f"Chat header = {contact_name}")
                _log("Chat verified")
                return True
            time.sleep(POLL_INTERVAL)
        _log(f"ERROR: chat header not verified for {contact_name}")
        return False

    def _find_composer(self):
        """Locate the conversation composer element.

        Older WhatsApp exposes it as an Edit named 'Type a message'; newer
        builds expose a nameless Edit in the bottom strip of the conversation
        pane (right of the chat list, below the message history).
        """
        named = self._first_control(self.COMPOSER_LABELS, ("Edit", "Document"))
        if named:
            return named
        if not self.window:
            return None
        try:
            window_rect = self.window.rectangle()
            bottom_edge = window_rect.top + int(window_rect.height() * 0.85)
            chat_left = window_rect.left + int(window_rect.width() * 0.34)
            candidates = []
            for item in self.window.descendants(control_type="Edit"):
                rect = item.rectangle()
                if rect.top >= bottom_edge and rect.right > chat_left:
                    candidates.append(item)
            if candidates:
                return max(candidates, key=lambda item: item.rectangle().width())
        except Exception as exc:
            _log(f"Composer geometry lookup failed: {exc}")
        return None

    def focus_message_composer(self) -> bool:
        """Locate and focus the actual composer after the chat was verified."""
        if not self.current_chat:
            _log("ERROR: refusing composer focus before chat verification")
            return False
        self._composer = self._find_composer()
        if not self._focus_control(self._composer):
            _log("ERROR: message composer not found")
            return False
        _log("Composer located and focused")
        return True

    def composer_contains(self, message: str) -> bool:
        value = self._read_value(self._composer)
        if not value:
            # The element can go stale after Chromium re-renders on input.
            self._composer = self._find_composer()
            value = self._read_value(self._composer)
        return _normalise(message) in _normalise(value)

    def type_message(self, message: str) -> bool:
        if not message.strip() or not self._composer or not self._send_keys:
            return False
        if not self._focus_control(self._composer):
            return False
        if not self._paste_text(message):
            return False
        deadline = time.time() + 2.0
        while time.time() < deadline:
            if self.composer_contains(message):
                _log(f"Message verified in composer = {message}")
                return True
            time.sleep(POLL_INTERVAL)
        _log("ERROR: message was not verified in composer")
        return False

    def send_message(self) -> bool:
        """Click Send, or Enter only while the populated composer has focus."""
        if not self._composer or not self._read_value(self._composer).strip():
            _log("ERROR: refusing to send without a populated composer")
            return False
        send_button = self._first_control(("Send",), ("Button",))
        if send_button:
            try:
                send_button.click_input()
                _log("Send triggered via Send button")
                return True
            except Exception as exc:
                _log(f"Send button click failed: {exc}")
        if self._focus_control(self._composer) and self._send_keys:
            try:
                self._send_keys("{ENTER}")
                _log("Send triggered via verified composer Enter")
                return True
            except Exception as exc:
                _log(f"Composer Enter failed: {exc}")
        return False

    @staticmethod
    def _tail_is_recent(tail: str, minutes: int = 15) -> bool:
        """True when a chat-preview tail carries today's time (or 'now').

        WhatsApp shows just-sent messages in the chat list as
        "<name> <time> <message>".  A fresh send must carry the current time;
        an old preview (from an earlier conversation) must NOT be treated as
        proof that THIS send succeeded.
        """
        if "now" in tail.casefold():
            return True
        # _normalise strips the colon, so "10:29 pm" arrives as "10 29 pm".
        match = re.search(r"(\d{1,2})[: ](\d{2})\s*(am|pm)", tail)
        if not match:
            return False
        hour = int(match.group(1)) % 12
        minute = int(match.group(2))
        if match.group(3).casefold() == "pm":
            hour += 12
        now = time.localtime()
        msg_minutes = hour * 60 + minute
        now_minutes = now.tm_hour * 60 + now.tm_min
        return abs(now_minutes - msg_minutes) <= minutes

    def _outgoing_message_matches(self, message: str, require_fresh: bool = False) -> bool:
        """Detect the sent message in WhatsApp's accessibility tree.

        On this build the right-pane bubble exposes only "10:26 pm Delivered"
        (no message text), while the left-pane chat list shows the live preview
        "Gokul 10:26 pm Hi".  Both sources are scanned:
          - right pane: the bubble itself exposes the text on other builds;
          - left pane:  the row for the CURRENT chat whose preview ends with
                        the message (optionally requiring a fresh timestamp).
        """
        if not self.window or not self.current_chat:
            return False
        wanted = _normalise(message)
        try:
            window_rect = self.window.rectangle()
            right_half = window_rect.left + int(window_rect.width() * 0.50)
            name_tokens = _normalise(self.current_chat).split()
            for item in self.window.descendants(control_type="DataItem"):
                text = _normalise(_safe_text(item))
                rect = item.rectangle()
                if not wanted or not text or wanted not in text:
                    continue
                if rect.left >= right_half:
                    return True
                if not name_tokens:
                    continue
                tokens = text.split()
                if tokens[: len(name_tokens)] != name_tokens:
                    continue
                tail = " ".join(tokens[len(name_tokens):])
                # After the name the row must start with a timestamp (colon is
                # stripped by _normalise, hence the space alternative), which
                # disambiguates "Gokul 10 26 pm Hi" from "Gokul Home 3 34 pm ...".
                if not re.match(r"^\d{1,2}[: ]\d{2}\s*(?:am|pm)", tail) and tail.casefold() != "now":
                    continue
                if require_fresh and not self._tail_is_recent(tail):
                    continue
                return True
        except Exception as exc:
            _log(f"Outgoing-message scan failed: {exc}")
        return False

    def verify_message_in_chat(self, message: str, timeout: float = SEND_TIMEOUT) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._outgoing_message_matches(message, require_fresh=True):
                _log("Sent outgoing message detected")
                return True
            time.sleep(POLL_INTERVAL)
        _log("ERROR: sent outgoing message not confirmed")
        return False

    def message_already_sent(self, message: str) -> bool:
        """Duplicate protection, called only in a retry after chat verification."""
        return self._outgoing_message_matches(message, require_fresh=False)


def find_whatsapp_search_results(requested_name: str, ui: WhatsAppDesktopUI) -> List[str]:
    """Return actual currently visible WhatsApp search-result names."""
    if not ui.window:
        return []
    results, _ = ui.wait_for_search_results(requested_name)
    return results
