"""Tests for WhatsApp Desktop UI automation workflow."""

from unittest.mock import MagicMock, patch
from app.tools.whatsapp import WhatsAppTool, score_contact_match


class TestGokulWorkflow:
    def test_gokul_exact_match_scores_high(self):
        scored = score_contact_match("Gokul", "Gokul")
        assert scored["score"] >= 0.99

    def test_gokul_single_match_end_to_end(self):
        tool = WhatsAppTool()
        ToolResult = __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult
        tool._open_whatsapp = lambda: ToolResult(success=True, message="ok", verified=True)
        tool._search_whatsapp_contact = lambda q: ToolResult(success=True, message="ok", verified=True)
        tool._collect_candidate_names = lambda name, inj: ["Gokul"]
        tool._ui.click_search_result = lambda n: True
        tool._ui.wait_for_chat_open = lambda n, timeout=10: True
        tool._ui.focus_message_composer = lambda: True
        tool._ui.type_message = lambda m: True
        tool._ui.send_message = lambda: True
        tool._ui.message_already_sent = lambda m: False
        tool._ui.verify_message_in_chat = lambda m, timeout=15: True

        res = tool.execute(contact="Gokul", message="Hi")
        assert res.success is True
        assert "Gokul" in res.message
        assert "Hi" in res.message

    def test_click_search_result_uses_uia(self):
        from app.automation.whatsapp_ui import WhatsAppDesktopUI
        ui = WhatsAppDesktopUI()
        mock_el = MagicMock()
        mock_el.window_text.return_value = "Gokul"
        ui.window = MagicMock()
        with patch.object(ui, "find_search_result_element", return_value=mock_el):
            assert ui.click_search_result("Gokul") is True
            mock_el.click_input.assert_called_once()


class TestSentVerification:
    """Verification of the sent message via the chat-list preview row."""

    def _make_ui(self, row_texts):
        from app.automation.whatsapp_ui import WhatsAppDesktopUI
        ui = WhatsAppDesktopUI()
        ui.window = MagicMock()
        win_rect = MagicMock()
        win_rect.left = 11
        win_rect.width = lambda: 1418
        win_rect.height = lambda: 889
        ui.window.rectangle.return_value = win_rect
        ui.current_chat = "Gokul"
        rows = []
        for text in row_texts:
            el = MagicMock()
            el.window_text.return_value = text
            rect = MagicMock()
            rect.left = 108
            rect.top = 300
            rect.right = 579
            rect.bottom = 414
            el.rectangle.return_value = rect
            rows.append(el)
        ui.window.descendants.return_value = rows
        return ui

    @staticmethod
    def _time_str(dt):
        """Formats a datetime like WhatsApp's stripped preview: '10 29 pm'."""
        hour = dt.strftime("%I").lstrip("0") or "12"
        return f"{hour} {dt.strftime('%M')} {dt.strftime('%p').lower()}"

    def test_fresh_preview_matches(self):
        import datetime
        ui = self._make_ui([f"Gokul {self._time_str(datetime.datetime.now())} Hi"])
        assert ui._outgoing_message_matches("Hi", require_fresh=True) is True

    def test_stale_preview_rejected_when_fresh_required(self):
        import datetime
        stale = datetime.datetime.now() - datetime.timedelta(hours=3)
        ui = self._make_ui([f"Gokul {self._time_str(stale)} Hi"])
        assert ui._outgoing_message_matches("Hi", require_fresh=True) is False
        assert ui._outgoing_message_matches("Hi", require_fresh=False) is True

    def test_other_chat_preview_ignored(self):
        import datetime
        now = datetime.datetime.now()
        old = now - datetime.timedelta(hours=3)
        ui = self._make_ui([f"Gokul Home {self._time_str(now)} some text", f"Paytm {self._time_str(old)} Hi"])
        assert ui._outgoing_message_matches("Hi", require_fresh=False) is False

    def test_message_not_in_preview(self):
        import datetime
        ui = self._make_ui([f"Gokul {self._time_str(datetime.datetime.now())} Hello"])
        assert ui._outgoing_message_matches("Hi") is False

    def test_tail_is_recent_handles_stripped_colon(self):
        import datetime
        from app.automation.whatsapp_ui import WhatsAppDesktopUI
        now = datetime.datetime.now()
        stale = now - datetime.timedelta(hours=3)
        assert WhatsAppDesktopUI._tail_is_recent(f"{self._time_str(now)} Hi") is True
        assert WhatsAppDesktopUI._tail_is_recent(f"{self._time_str(stale)} Hi") is False
        assert WhatsAppDesktopUI._tail_is_recent("now Hi") is True

    def test_find_composer_geometry_fallback(self):
        from app.automation.whatsapp_ui import WhatsAppDesktopUI
        ui = WhatsAppDesktopUI()
        ui.window = MagicMock()
        ui.window.rectangle.return_value = MagicMock(left=11, top=1, width=lambda: 1418, height=lambda: 889)
        named = MagicMock()
        named.exists.return_value = False
        # nameless Edit at the bottom of the conversation pane
        composer = MagicMock()
        composer.rectangle.return_value = MagicMock(left=749, top=816, right=1336, bottom=850)
        search_edit = MagicMock()
        search_edit.rectangle.return_value = MagicMock(left=210, top=172, right=486, bottom=203)
        with patch.object(ui, "_first_control", return_value=None), \
             patch.object(ui.window, "descendants", return_value=[search_edit, composer]):
            found = ui._find_composer()
            assert found is composer
            assert found is not search_edit
