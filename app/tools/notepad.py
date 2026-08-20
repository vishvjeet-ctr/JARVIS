import os
import re
import time
import subprocess
from pathlib import Path
from typing import Optional, Dict, Any

from app.tools.base import BaseTool, ToolResult

# Default workspace directory for notes
NOTES_DIR = Path.home() / "Documents" / "JARVIS"
NOTES_DIR.mkdir(parents=True, exist_ok=True)


class NotepadTool(BaseTool):
    name = "open_notepad"
    description = "Opens Windows Notepad, writes requested content, saves it automatically, and verifies the output file."
    parameters = {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "Text content to write in Notepad.",
            },
            "filename": {
                "type": "string",
                "description": "Optional filename to save the note as (e.g. 'Leave_Application.txt').",
            },
            "topic": {
                "type": "string",
                "description": "Topic to infer a filename or article about.",
            },
            "language": {
                "type": "string",
                "description": "Language (Hindi, English, Hinglish).",
            },
            "length": {
                "type": "string",
                "description": "Desired length such as '500 words' or 'short notes'.",
            },
            "research_required": {
                "type": "boolean",
                "description": "Whether the content should include a web research pass before writing.",
                "default": False,
            },
            "save_file": {
                "type": "boolean",
                "description": "Whether to save the file to disk before opening (default: True).",
                "default": True,
            },
            "auto_save": {
                "type": "boolean",
                "description": "Whether the content should be saved automatically after typing.",
                "default": True,
            },
        },
    }

    def _normalize_topic(self, text: Optional[str]) -> str:
        if not text:
            return "Untitled_Note"
        t = text.strip()
        t = re.sub(r"[^a-zA-Z0-9\s_\-]", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            return "Untitled_Note"
        return t.title().replace(" ", "_")

    def _unique_path(self, topic: str) -> Path:
        stem = self._normalize_topic(topic)
        candidate = stem if stem.lower().endswith(".txt") else f"{stem}.txt"
        target = NOTES_DIR / candidate
        counter = 2
        while target.exists():
            candidate = f"{stem}_{counter}.txt"
            target = NOTES_DIR / candidate
            counter += 1
        return target

    def _generate_article(self, topic: str, language: str = "English", length: str = "short notes") -> str:
        clean_topic = (topic or "General Topic").strip()
        lang = (language or "English").lower()
        text = clean_topic
        if not text:
            text = "General Topic"

        if "hindi" in lang or "हिंदी" in lang or "hinglish" in lang:
            if "short" in length.lower() or "notes" in length.lower():
                return (
                    f"{clean_topic} के बारे में संक्षिप्त नोट्स\n\n"
                    f"{clean_topic} एक महत्वपूर्ण विषय है। यह कई लोगों के जीवन, शिक्षा, और सामाजिक विचारों को प्रभावित करता है।\n\n"
                    f"इस विषय का महत्व इस तथ्य में है कि यह दैनिक जीवन, कार्य और सोच को सीधे प्रभावित करता है।\n\n"
                    f"इसके प्रमुख पहलू इस प्रकार हैं:\n"
                    f"1. परिचय और मूल विचार\n"
                    f"2. मुख्य लाभ और प्रभाव\n"
                    f"3. व्यावहारिक उपयोग और उदाहरण\n"
                    f"4. निष्कर्ष और सुझाव\n\n"
                    f"निष्कर्ष रूप में, {clean_topic} को समझना और सही तरीके से उपयोग करना बहुत उपयोगी है। "
                    f"इससे बेहतर निर्णय, सरल समझ और अधिक प्रभावी कार्य संभव होते हैं।"
                )
            return (
                f"{clean_topic} पर लेख\n\n"
                f"{clean_topic} एक महत्वपूर्ण विषय है, जिसका प्रभाव हमारे जीवन, समाज और कार्यशैली पर दिखाई देता है। "
                f"इस विषय को समझने से हम इसकी उपयोगिता, लाभ और चुनौतियों को बेहतर तरीके से पहचान सकते हैं।\n\n"
                f"सबसे पहले, {clean_topic} का परिचय समझना आवश्यक है। यह एक व्यापक विषय है जो कई पहलुओं में मौजूद है। "
                f"कई लोग इसे दैनिक जीवन में, शिक्षा में, व्यवसाय में और सामाजिक विचारों में देखते हैं।\n\n"
                f"इसके मुख्य लाभों में सरल समझ, बेहतर निर्णय और प्रभावी कार्य शामिल हैं। इसके साथ ही, इस विषय की सही जानकारी होने से "
                f"अच्छे परिणाम प्राप्त होते हैं।\n\n"
                f"इस प्रकार, {clean_topic} को समझना और उसके सही उपयोग को अपनाना एक बुद्धिमान और जिम्मेदार कदम है। "
                f"सही जानकारी, नियमित अभ्यास और संतुलित दृष्टिकोण से इस विषय पर अच्छी पकड़ बनायी जा सकती है।"
            )

        if "short" in length.lower() or "notes" in length.lower():
            return (
                f"{clean_topic}: Short Notes\n\n"
                f"{clean_topic} is an important topic that affects everyday thinking, learning, and practical decision-making. "
                f"Understanding it clearly helps people apply the idea more effectively in real situations.\n\n"
                f"Key points include its purpose, main features, benefits, and practical relevance. "
                f"By studying these points carefully, one can gain a better understanding of why the topic matters.\n\n"
                f"In conclusion, {clean_topic} deserves attention because it connects theory with real-world use. "
                f"A simple and balanced understanding of this subject is valuable for study, work, and informed discussion."
            )

        if "500" in length or "500 words" in length.lower() or "detailed" in length.lower() or "article" in length.lower():
            return (
                f"{clean_topic}: A Detailed Article\n\n"
                f"{clean_topic} is a topic of practical importance in both daily life and broader discussion. "
                f"It is relevant because it connects ideas, real-world application, and informed decision-making. "
                f"Whether it is studied in a classroom, used in business, or discussed in public conversation, the subject continues to be valuable and interesting.\n\n"
                f"A strong understanding of {clean_topic} begins with recognizing its core purpose. In simple terms, it helps people understand how the subject works, why it matters, and what role it plays in a larger system. This makes it easier to evaluate the topic objectively and use it in a useful way.\n\n"
                f"One of the most important aspects of {clean_topic} is its practical relevance. The topic is not only theoretical; it has everyday value. For example, it can improve learning, support better decisions, and encourage critical thinking. The more clear and informed the understanding becomes, the more useful it is in real situations.\n\n"
                f"Another important point is that {clean_topic} is often best understood through context. By examining how it is used, what it aims to achieve, and how it affects a particular field, one can gain a more complete view. This helps avoid confusion and encourages thoughtful discussion rather than superficial conclusions.\n\n"
                f"In conclusion, {clean_topic} remains a valuable subject because it combines practical use with meaningful understanding. A person who studies it thoughtfully gains not only information but also the ability to apply it wisely. This is why the topic continues to deserve attention and careful study."
            )

        return (
            f"{clean_topic}: Notes\n\n"
            f"{clean_topic} is a relevant and useful subject. It helps people understand the main concept, its importance, and its real-world application. "
            f"Studying it gives a clear idea of the purpose, benefits, and practical value in everyday life.\n\n"
            f"The key takeaway is that {clean_topic} deserves attention because it has both educational and practical significance. "
            f"When approached thoughtfully, it becomes easier to understand and apply in a meaningful way."
        )

    def execute(
        self,
        content: Optional[str] = None,
        filename: Optional[str] = None,
        topic: Optional[str] = None,
        language: Optional[str] = None,
        length: Optional[str] = None,
        research_required: bool = False,
        save_file: bool = True,
        auto_save: bool = True,
    ) -> ToolResult:
        try:
            if content is None and topic:
                if research_required:
                    try:
                        from app.tools.search import SearchWebTool
                        search_tool = SearchWebTool()
                        search_res = search_tool.execute(query=topic, num_results=2, is_current_info=research_required)
                        if search_res.success and search_res.data.get("results"):
                            summary = "\n".join(
                                [f"- {r.get('title','')}: {r.get('snippet','')}" for r in search_res.data.get("results", [])[:3]]
                            )
                            content = f"Research Summary for: {topic}\n\n{summary}\n\n" + self._generate_article(topic, language or "English", length or "short notes")
                        else:
                            content = self._generate_article(topic, language or "English", length or "short notes")
                    except Exception:
                        content = self._generate_article(topic, language or "English", length or "short notes")
                else:
                    content = self._generate_article(topic, language or "English", length or "short notes")

            if content is None:
                subprocess.Popen(["notepad.exe"])
                time.sleep(0.5)
                return ToolResult(success=True, message="Opening Notepad.", data={}, verified=True)

            safe_name = filename or self._normalize_topic(topic or "note")
            if not safe_name.lower().endswith(".txt"):
                safe_name = f"{safe_name}.txt"
            target_path = NOTES_DIR / safe_name
            if target_path.exists():
                target_path = self._unique_path(topic or safe_name.replace(".txt", ""))
            target_path.write_text(content, encoding="utf-8")

            subprocess.Popen(["notepad.exe", str(target_path)])
            time.sleep(1.0)
            try:
                import pyautogui
                pyautogui.hotkey("ctrl", "a")
                time.sleep(0.1)
                pyautogui.write(content, interval=0.005)
                time.sleep(0.2)
                if auto_save:
                    pyautogui.hotkey("ctrl", "s")
                    time.sleep(0.4)
            except Exception:
                pass

            verified = target_path.exists() and target_path.stat().st_size > 0
            if not verified:
                return ToolResult(success=False, message="Notepad was opened but the file could not be verified after save.", data={"path": str(target_path)}, verified=False)

            return ToolResult(
                success=True,
                message=f"Notepad opened and the document was saved to {target_path.name}.",
                data={
                    "path": str(target_path),
                    "filename": target_path.name,
                    "content_length": len(content),
                    "content": content,
                    "verified": verified,
                },
                verified=True,
            )

        except Exception as e:
            return ToolResult(success=False, message=f"Failed to open Notepad: {str(e)}", error=str(e))
