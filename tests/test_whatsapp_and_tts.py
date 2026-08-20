"""Tests for contact selection parsing and message intent extraction."""

import pytest
from app.agent.contact_selection import (
    resolve_contact_selection,
    build_disambiguation_prompt,
    is_cancel_response,
    is_retry_yes,
    is_retry_no,
)
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.voice.language import detect_language_mode, select_edge_voice, preprocess_for_speech


class TestContactSelection:
    def test_first_one_english(self):
        candidates = [{"candidate": "Raj Kumar"}, {"candidate": "Raj Sharma"}]
        assert resolve_contact_selection("first one", candidates) == 0

    def test_second_wale_hinglish(self):
        candidates = [{"candidate": "Raj Kumar"}, {"candidate": "Raj Sharma"}]
        assert resolve_contact_selection("second wale ko", candidates) == 1

    def test_pehle_wale_hindi(self):
        candidates = [{"candidate": "Raj Kumar"}, {"candidate": "Raj Sharma"}]
        assert resolve_contact_selection("पहले वाले को", candidates) == 0

    def test_doosre_wale(self):
        candidates = [{"candidate": "Raj Kumar"}, {"candidate": "Raj Sharma"}]
        assert resolve_contact_selection("doosre wale ko bhejo", candidates) == 1

    def test_number_two(self):
        candidates = [{"name": "A"}, {"name": "B"}, {"name": "C"}]
        assert resolve_contact_selection("number two", candidates) == 1

    def test_name_match(self):
        candidates = [{"candidate": "Raj Kumar"}, {"candidate": "Raj Sharma"}]
        assert resolve_contact_selection("Raj Sharma", candidates) == 1

    def test_cancel(self):
        assert is_cancel_response("cancel") is True
        assert is_cancel_response("chhodo") is True

    def test_retry_yes_no(self):
        assert is_retry_yes("haan") is True
        assert is_retry_yes("do bara karo") is True
        assert is_retry_no("nahi") is True


class TestDisambiguationPrompt:
    def test_two_contacts_natural_prompt(self):
        prompt = build_disambiguation_prompt("Raj", ["Raj Kumar", "Raj Sharma"])
        assert "do contacts" in prompt.lower()
        assert "Raj Kumar" in prompt
        assert "Raj Sharma" in prompt
        assert "pehle" in prompt.lower()

    def test_three_contacts(self):
        prompt = build_disambiguation_prompt("Radhe Shyam", ["A", "B", "C"])
        assert "teen" in prompt.lower()


class TestMessageIntentParsing:
    def setup_method(self):
        self.memory = JarvisMemory()
        self.brain = JarvisBrain(memory=self.memory)

    def test_ravi_ko_hi_send(self):
        result = self.brain._extract_generic_message("ravi ko hi send kar do")
        assert result is not None
        assert result["contact"].lower() == "ravi"
        assert result["message"].lower() == "hi"

    def test_raj_ko_bolo_message(self):
        result = self.brain._extract_generic_message("raj ko bolo main 8 baje aaunga")
        assert result is not None
        assert "raj" in result["contact"].lower()
        assert "8 baje" in result["message"].lower()

    def test_priya_whatsapp_pe(self):
        result = self.brain._extract_generic_message("priya ko whatsapp pe good morning bhej do")
        assert result is not None
        assert "priya" in result["contact"].lower()
        assert "good morning" in result["message"].lower()

    def test_radhe_shyam_message_karo_ki(self):
        result = self.brain._extract_generic_message(
            "radhe shyam ko message karo ki main kal aa raha hoon"
        )
        assert result is not None
        assert "radhe shyam" in result["contact"].lower()
        assert "kal" in result["message"].lower()

    def test_usko_hi_bhejo(self):
        result = self.brain._extract_generic_message("usko hi bhejo")
        assert result is not None
        assert result["contact"].lower() == "usko"
        assert result["message"].lower() == "hi"


class TestLanguageDetection:
    def test_hindi_devanagari(self):
        assert detect_language_mode("आपका नाम क्या है?") == "hindi"

    def test_hinglish(self):
        assert detect_language_mode("Ek minute, main abhi check karta hoon.") == "hinglish"

    def test_english(self):
        assert detect_language_mode("Open Chrome browser please.") == "english"

    def test_hindi_voice_selection(self):
        assert "hi-IN" in select_edge_voice("hindi")

    def test_preprocess_natural(self):
        result = preprocess_for_speech(
            "Operation successfully completed.",
            "hinglish",
        )
        assert "ho gaya" in result.lower()


class TestMultiWordNameParsing:
    """Verify that multi-word names like 'Radhe Shyam' are parsed correctly
    and the message is not accidentally included in the contact name."""

    def setup_method(self):
        self.brain = JarvisBrain(memory=JarvisMemory())

    # ---- KEY TEST: Radhe Shyam ko Hi message kar do ----
    def test_radhe_shyam_ko_hi_message_kar_do(self):
        result = self.brain._extract_generic_message("Radhe Shyam ko Hi message kar do.")
        assert result is not None, "Pattern must parse this command"
        assert result["contact"].lower() == "radhe shyam", f"Expected 'radhe shyam', got '{result['contact']}'"
        assert result["message"].lower() == "hi", f"Expected 'hi', got '{result['message']}'"

    # ---- Radhe Shyam ko Hi bhej do ----
    def test_radhe_shyam_ko_hi_bhej_do(self):
        result = self.brain._extract_generic_message("Radhe Shyam ko Hi bhej do.")
        assert result is not None
        assert result["contact"].lower() == "radhe shyam"
        assert result["message"].lower() == "hi"

    # ---- Radhe Shyam ko WhatsApp pe Hi send karo ----
    def test_radhe_shyam_whatsapp_pe(self):
        result = self.brain._extract_generic_message("Radhe Shyam ko WhatsApp pe Hi send karo.")
        assert result is not None
        assert result["contact"].lower() == "radhe shyam"
        assert "hi" in result["message"].lower()

    # ---- Radhe Shyam ko message karo ki main kal aaunga ----
    def test_radhe_shyam_message_karo_ki(self):
        result = self.brain._extract_generic_message("Radhe Shyam ko message karo ki main kal aaunga.")
        assert result is not None
        assert result["contact"].lower() == "radhe shyam"
        assert "kal aaunga" in result["message"].lower()

    # ---- Anshu bhaiya ko good morning bhej do ----
    # Spec Example C: recipient stays "Anshu bhaiya" (the WhatsApp search
    # layer strips the relationship word internally before typing).
    def test_anshu_bhaiya_relationship_strip(self):
        result = self.brain._extract_generic_message("Anshu bhaiya ko good morning bhej do.")
        assert result is not None
        assert result["contact"].lower() == "anshu bhaiya", f"Expected 'anshu bhaiya', got '{result['contact']}'"
        assert result["message"].lower() == "good morning", f"Expected 'good morning', got '{result['message']}'"

    # ---- Raj ko bol do main 8 baje aaunga ----
    def test_raj_ko_bol_do(self):
        result = self.brain._extract_generic_message("Raj ko bol do main 8 baje aaunga.")
        assert result is not None
        assert result["contact"].lower() == "raj"
        assert "8 baje" in result["message"].lower()

    # ---- Priya ko hello send kar do ----
    def test_priya_ko_hello_send_kar_do(self):
        result = self.brain._extract_generic_message("Priya ko hello send kar do.")
        assert result is not None
        assert result["contact"].lower() == "priya"
        assert result["message"].lower() == "hello"

    # ---- usko Hi bhej do (pronoun) ----
    def test_usko_pronoun_hi_bhej_do(self):
        result = self.brain._extract_generic_message("usko Hi bhej do.")
        assert result is not None
        assert result["contact"].lower() == "usko"
        assert result["message"].lower() == "hi"


class TestHinglishSpokenSummary:
    """Verify that the executor synthesizes natural Hinglish responses."""

    def test_whatsapp_send_spoken_summary(self):
        from app.automation.executor import TaskExecutor
        from app.agent.memory import JarvisMemory

        executor = TaskExecutor(memory=JarvisMemory())
        plan = [{
            "step": 1,
            "tool": "send_whatsapp",
            "args": {"contact": "Radhe Shyam", "message": "Hi"},
        }]
        result = executor._synthesize_spoken_summary(
            ["Ho gaya, Radhe Shyam ko Hi bhej diya."], plan, True
        )
        assert "radhe shyam" in result.lower() or "bhej" in result.lower()

    def test_app_open_spoken_summary(self):
        from app.automation.executor import TaskExecutor
        from app.agent.memory import JarvisMemory

        executor = TaskExecutor(memory=JarvisMemory())
        plan = [{"step": 1, "tool": "open_application", "args": {"name": "Chrome"}}]
        result = executor._synthesize_spoken_summary(["Chrome opened."], plan, True)
        assert "chrome" in result.lower()
        # Must not say "Done. I opened Chrome." — should be Hinglish
        assert "done. i" not in result.lower()
