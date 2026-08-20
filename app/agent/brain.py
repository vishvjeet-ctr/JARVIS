import os
import json
import re
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
from app.config import config
from app.agent.profile import profile_manager
from app.agent.contacts import contact_manager, ContactResolutionResult, PRONOUNS
from app.agent.contact_selection import (
    resolve_contact_selection,
    is_cancel_response,
    is_retry_yes,
    is_retry_no,
)
from app.agent.llm_provider import build_provider, LLMProvider, LLMProviderError
from app.agent.file_selection import resolve_file_selection, build_filesystem_disambiguation_prompt
from app.agent.prompts import JARVIS_SYSTEM_PROMPT, INTENT_EXTRACTION_PROMPT
from app.agent.memory import JarvisMemory
from app.agent.security import SecurityGuard
from app.memory.activity import ActivityMemoryService, activity_memory
from app.tools.website_registry import website_registry, resolve_website, _looks_like_domain
from app.tools.apps import KNOWN_APPS
from app.tools.filesystem import (
    USER_DESKTOP,
    find_files_by_name,
    find_folders_by_name,
    location_label,
    resolve_location,
)
from app.automation.task_state import FilesystemTaskState

logger = logging.getLogger("JARVIS.Brain")

# Keywords that signal real-time / current information queries
CURRENT_INFO_KEYWORDS = [
    "recent", "currently", "current", "latest", "today", "yesterday", "tonight", "this week",
    "breaking", "plane crash", "accident", "crash", "news", "released", "happened", "price",
    "weather", "score", "match", "election", "stock", "taja", "khabar", "baare mein batao",
    "kya chal raha", "kya hua", "update", "developments", "अभी", "हाल का", "नया", "ताज़ा", "मौसम",
    "वर्तमान", "president", "prime minister", "pm", "minister", "president of", "prime minister of",
    "latest version", "current price", "who won", "winner", "latest match", "today's weather", "weather kya",
    "कौन हैं", "कौन है", "राष्ट्रपति", "प्रधानमंत्री", "मौसम", "की कीमत", "latest ai news", "ai news"
]

SEARCH_TRIGGER_KEYWORDS = [
    "search", "google", "internet", "web", "dhoondo", "dekh ke batao", "check karo",
    "search karo", "find out", "look up", "tell me about", "खोजो", "सर्च",
    "president", "prime minister", "latest", "current", "weather", "price", "version", "news",
    "crash", "winner", "result", "schedule", "update", "release", "वर्तमान", "राष्ट्रपति", "प्रधानमंत्री"
]

# Static high-confidence factual knowledge base
KNOWLEDGE_BASE = {
    "what is python": "Python is an interpreted, high-level, dynamically typed programming language widely used for artificial intelligence, automation, data science, and web development.",
    "python kya hai": "Python ek powerful, high-level aur versatile programming language hai jo web development, AI, automation aur data science mein widely use hoti hai.",
    "what is ai": "Artificial Intelligence is the simulation of human intelligence processes by computer systems, including learning, reasoning, and self-correction.",
    "ai kya hai": "AI yaani Artificial Intelligence aisi technology hai jo machines ko insano ki tarah sochne, samajhne aur decision lene ki kshamta deti hai.",
    "who are you": "I am JARVIS, your personal Windows AI assistant and automation agent.",
    "aap kaun ho": "Main JARVIS hoon, aapka personal Windows AI assistant aur automation agent.",
    "tum kaun ho": "Main JARVIS hoon, aapka personal Windows AI assistant aur automation agent.",
    "who is the prime minister of india": "The Prime Minister of India is Narendra Modi.",
    "who is prime minister of india": "The Prime Minister of India is Narendra Modi.",
    "who is the pm of india": "The Prime Minister of India is Narendra Modi.",
    "who is pm of india": "The Prime Minister of India is Narendra Modi.",
    "pm of india": "The Prime Minister of India is Narendra Modi.",
    "current pm of india": "The Prime Minister of India is Narendra Modi.",
    "who is the current prime minister of india": "The Prime Minister of India is Narendra Modi.",
    "india ke prime minister kaun hain": "India ke Prime Minister Narendra Modi hain.",
    "india ke pm kaun hain": "India ke Prime Minister Narendra Modi hain.",
    "india ke pradhan mantri kaun hain": "India ke Pradhan Mantri Narendra Modi hain.",
    "bharat ke pradhan mantri kaun hain": "Bharat ke Pradhan Mantri Narendra Modi hain.",
    "bharat ke pm kaun hain": "Bharat ke Prime Minister Narendra Modi hain.",
    "भारत के प्रधानमंत्री कौन हैं": "भारत के प्रधानमंत्री नरेंद्र मोदी हैं।",
    "भारत के वर्तमान प्रधानमंत्री कौन हैं": "भारत के वर्तमान प्रधानमंत्री नरेंद्र मोदी हैं।",
    "bharat ke vartaman pradhan mantri kaun hain": "Bharat ke vartaman Pradhan Mantri Narendra Modi hain.",
    "who is the president of india": "The President of India is Droupadi Murmu.",
    "president of india": "The President of India is Droupadi Murmu.",
    "bharat ke rashtrapati kaun hain": "Bharat ke Rashtrapati Droupadi Murmu hain.",
}


class JarvisBrain:
    """Intelligent AI Reasoning, Intent Classification, and Execution Engine for JARVIS."""

    def __init__(self, memory: Optional[JarvisMemory] = None, activity_store: Optional[ActivityMemoryService] = None):
        self.memory = memory or JarvisMemory(conversation_timeout=config.conversation_timeout)
        self.activity_store = activity_store or activity_memory
        self.provider = config.llm_provider
        self.user_name = profile_manager.user_name
        self.user_title = profile_manager.user_title
        # Primary LLM gateway (OpenRouter when key is configured). None keeps
        # JARVIS fully offline on the semantic intent engine.
        self.llm_provider: Optional[LLMProvider] = build_provider()
        if self.llm_provider is not None:
            logger.info(f"[LLM] Active gateway: {self.llm_provider.name} (model={getattr(self.llm_provider, 'model', '?')})")

    def plan_and_reason(self, user_text: str, tools_schema: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Translates natural language or voice command into a structured execution plan."""
        clean_text = user_text.strip()
        normalized = re.sub(r"[,\.!?।]", "", clean_text.lower()).strip()

        # 0. Check pending retry for failed WhatsApp send
        pending_retry = self.memory.get_pending_retry()
        if pending_retry:
            if is_retry_yes(normalized):
                self.memory.clear_pending_retry()
                decision = {
                    "goal": f"retry WhatsApp message to {pending_retry.get('contact')}",
                    "action": "SEND_MESSAGE",
                    "intent": "MESSAGE_CONTACT",
                    "target": pending_retry.get("contact"),
                    "environment": "BOTH",
                    "plan": [{
                        "step": 1,
                        "tool": "send_whatsapp",
                        "args": {
                            "contact": pending_retry.get("contact"),
                            "contact_id": pending_retry.get("contact_id"),
                            "message": pending_retry.get("message"),
                            "selected_contact": pending_retry.get("selected_contact"),
                            "skip_search": True,
                        },
                        "description": f"Retry WhatsApp to {pending_retry.get('contact')}",
                    }],
                    "speech_ack": "Thik hai, dobara try karta hoon.",
                    "requires_confirmation": False,
                }
                self._log_debug_panel(clean_text, decision)
                return decision
            if is_retry_no(normalized) or is_cancel_response(normalized):
                self.memory.clear_pending_retry()
                self.memory.clear_pending_disambiguation()
                self.memory.clear_pending_whatsapp_task()
                decision = {
                    "goal": "cancel pending retry",
                    "action": "CANCEL",
                    "intent": "CONVERSATION",
                    "environment": "LOCAL",
                    "plan": [],
                    "speech_ack": "Theek hai, cancel kar diya.",
                    "requires_confirmation": False,
                }
                self._log_debug_panel(clean_text, decision)
                return decision

        # 0b. Check pending disambiguation (e.g. User choosing between multiple contacts)
        pending_disambig = self.memory.get_pending_disambiguation()
        if pending_disambig:
            if is_cancel_response(normalized):
                self.memory.clear_pending_disambiguation()
                self.memory.clear_pending_whatsapp_task()
                decision = {
                    "goal": "cancel contact selection",
                    "action": "CANCEL",
                    "intent": "CONVERSATION",
                    "environment": "LOCAL",
                    "plan": [],
                    "speech_ack": "Theek hai, cancel kar diya.",
                    "requires_confirmation": False,
                }
                self._log_debug_panel(clean_text, decision)
                return decision
            resolved_plan = self._handle_disambiguation_response(normalized, pending_disambig)
            if resolved_plan:
                self.memory.clear_pending_disambiguation()
                self._log_debug_panel(clean_text, resolved_plan)
                return resolved_plan

        # 0c. Keep filesystem ambiguity separate from contacts.
        pending_filesystem = self.memory.get_pending_filesystem_task()
        if pending_filesystem:
            if is_cancel_response(normalized):
                self.memory.clear_pending_filesystem_task()
                decision = {
                    "goal": "cancel folder action",
                    "action": "CANCEL",
                    "intent": "CONVERSATION",
                    "environment": "LOCAL",
                    "plan": [],
                    "speech_ack": "Theek hai, folder wala kaam cancel kar diya.",
                    "requires_confirmation": False,
                }
                self._log_debug_panel(clean_text, decision)
                return decision
            selected = resolve_file_selection(normalized, pending_filesystem.get("candidates", []))
            if selected is not None:
                self.memory.clear_pending_filesystem_task()
                decision = self._continue_filesystem_task(pending_filesystem, selected)
                self._log_debug_panel(clean_text, decision)
                return decision
            if self._looks_like_new_command(clean_text):
                self.memory.clear_pending_filesystem_task()
            else:
                decision = {
                    "goal": "clarify folder selection",
                    "action": "CLARIFICATION",
                    "intent": "FILESYSTEM",
                    "environment": "LOCAL",
                    "plan": [],
                    "speech_ack": "Pehla, doosra, ya location ka naam bol dijiye.",
                    "requires_confirmation": False,
                }
                self._log_debug_panel(clean_text, decision)
                return decision

        # 1. Check pending confirmations
        pending = self.memory.get_pending_confirmation()
        if pending and any(word in normalized for word in ["yes", "proceed", "sure", "do it", "confirm", "haan", "theek hai"]):
            self.memory.clear_pending_confirmation()
            decision = {
                "goal": "confirm pending action",
                "action": "CONFIRMATION_ACCEPTED",
                "intent": "CONFIRMATION_ACCEPTED",
                "environment": "LOCAL",
                "plan": pending["plan"].get("plan", []) if isinstance(pending.get("plan"), dict) else pending.get("plan", []),
                "speech_ack": "Proceeding with confirmed action.",
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision
        elif pending and any(word in normalized for word in ["no", "stop", "cancel", "dont", "abort", "nahi", "ruk jao"]):
            self.memory.clear_pending_confirmation()
            decision = {
                "goal": "reject pending action",
                "action": "CONFIRMATION_REJECTED",
                "intent": "CONFIRMATION_REJECTED",
                "environment": "LOCAL",
                "plan": [],
                "speech_ack": "Action canceled.",
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision
        elif pending and pending.get("plan", {}).get("kind") == "filesystem" and self._looks_like_new_command(clean_text):
            self.memory.clear_pending_confirmation()

        # 2. Check stop command
        if normalized in ["stop", "jarvis stop", "hey jarvis stop", "cancel", "abort", "quiet", "jarvis cancel", "ruk jao", "chup"]:
            decision = {
                "goal": "stop execution and standby",
                "action": "STOP",
                "intent": "STOP",
                "environment": "LOCAL",
                "plan": [],
                "speech_ack": f"Standing by, {self.user_name} {self.user_title}.",
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision

        # 3. Check sleep command
        if normalized in ["sleep jarvis", "jarvis sleep", "stand by", "standby", "go to sleep", "so jao", "rest karo"]:
            decision = {
                "goal": "enter standby mode",
                "action": "SLEEP",
                "intent": "SLEEP",
                "environment": "LOCAL",
                "plan": [],
                "speech_ack": config.sleep_message,
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision

        # 4. Check wake phrases
        if normalized in [
            "wake up jarvis", "jarvis wake up", "wake up", "wake up jervis",
            "jarvis", "hey jarvis", "are you there", "jarvis are you there",
            "hey jarvis are you there", "hi jarvis", "hello jarvis"
        ]:
            decision = {
                "goal": "assistant wake greeting",
                "action": "WAKE",
                "intent": "WAKE",
                "environment": "LOCAL",
                "target": "JARVIS",
                "plan": [],
                "speech_ack": config.wake_greeting,
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision

        # 5. Check voice diagnostic command
        if any(kw in normalized for kw in ["test your voice", "test voice", "voice test", "check your voice", "aawaz test karo"]):
            decision = {
                "goal": "test voice audio playback",
                "action": "SYSTEM_ACTION",
                "intent": "VOICE_TEST",
                "environment": "LOCAL",
                "plan": [],
                "speech_ack": f"Hello {self.user_name} {self.user_title}, this is a JARVIS voice test.",
                "requires_confirmation": False,
            }
            self._log_debug_panel(clean_text, decision)
            return decision

        # 6. Check Personal Memory / Activity queries
        activity_memory_res = self._handle_activity_memory(clean_text)
        if activity_memory_res:
            activity_memory_res.setdefault("environment", "LOCAL")
            self._log_debug_panel(clean_text, activity_memory_res)
            return activity_memory_res

        # 6b. Check Personal Identity
        personal_res = self._check_personal_memory(normalized, clean_text)
        if personal_res:
            personal_res.setdefault("environment", "LOCAL")
            self._log_debug_panel(clean_text, personal_res)
            return personal_res

        # 7. Check Direct Knowledge / Factual queries
        knowledge_res = self._check_general_knowledge(normalized, clean_text)
        if knowledge_res:
            knowledge_res.setdefault("environment", "LOCAL")
            self._log_debug_panel(clean_text, knowledge_res)
            return knowledge_res

        # 8. Try LLM gateway (OpenRouter primary, OpenAI/Gemini legacy fallbacks)
        decision = self._call_llm_gateway(clean_text, tools_schema)
        if decision is not None:
            self._log_debug_panel(clean_text, decision)
            return decision

        # 9. Comprehensive Semantic Intent & Action Router (Offline / Bilingual Hindi/English)
        decision = self._semantic_intent_parse(clean_text)
        self._log_debug_panel(clean_text, decision)
        return decision

    def _log_debug_panel(self, user_input: str, decision: Dict[str, Any]) -> None:
        """Outputs structured 'WHAT AM I ASKING?' developer logs."""
        goal = decision.get("goal") or "N/A"
        action = decision.get("action") or decision.get("intent") or "UNKNOWN"
        target = decision.get("target") or "N/A"
        env = decision.get("environment") or "UNKNOWN"
        browser = decision.get("browser") or "Chrome"
        search_req = decision.get("search_required", False)
        raw_plan = decision.get("plan", [])
        tools = [p.get("tool") if isinstance(p, dict) else str(p) for p in raw_plan] if raw_plan else []

        log_box = (
            f"\n"
            f"================ [DEBUG: WHAT AM I ASKING?] ================\n"
            f"  USER INPUT      : {user_input!r}\n"
            f"  UNDERSTOOD AS:\n"
            f"    Goal            : {goal}\n"
            f"    Action / Intent : {action}\n"
            f"    Environment     : {env}\n"
            f"    Target          : {target}\n"
            f"    Browser         : {browser}\n"
            f"    Search Required : {search_req}\n"
            f"  SELECTED TOOLS  : {tools}\n"
            f"============================================================"
        )
        logger.info(log_box)

    def _handle_activity_memory(self, clean_text: str) -> Optional[Dict[str, Any]]:
        """Answer local activity questions without sending history to an LLM."""
        text = (clean_text or "").strip()
        normalized = text.casefold()
        is_delete = (
            "memory" in normalized
            and any(word in normalized for word in ("delete", "clear", "remove", "mitao", "hatao", "delete kar"))
        )
        if is_delete:
            plan = [{
                "step": 1,
                "tool": "delete_activity_memory",
                "args": {"confirmed": True},
                "description": "Delete local activity memory",
            }]
            self.memory.set_pending_confirmation({"plan": plan}, "Aapki activity memory permanently delete kar du?")
            return {
                "goal": "delete personal activity memory",
                "action": "SYSTEM_ACTION",
                "intent": "ACTIVITY_MEMORY",
                "environment": "LOCAL",
                "target": "ActivityMemory",
                "plan": [],
                "speech_ack": "Aapki activity memory permanently delete kar du?",
                "requires_confirmation": True,
            }
        if self.activity_store.is_memory_question(text):
            response = self.activity_store.query_memory(text)
            return {
                "goal": "query personal activity memory",
                "action": "GENERAL_QUESTION",
                "intent": "ACTIVITY_MEMORY",
                "environment": "LOCAL",
                "target": "ActivityMemory",
                "plan": [],
                "speech_ack": response["answer"],
                "requires_confirmation": False,
                "memory_events": response.get("events", []),
            }
        return None

    def _check_personal_memory(self, normalized: str, clean_text: str) -> Optional[Dict[str, Any]]:
        """Handles personal identity questions."""
        name_patterns = [
            "mera naam kya hai", "mera naam batao", "mera naam kya he", "mera naam",
            "what is my name", "who am i", "do you know my name", "mera nam kya hai",
            "मेरा नाम क्या है", "मेरा नाम क्या हे", "मेरा नाम बताओ", "मैं कौन हूँ", "mein kaun hoon",
        ]
        t = re.sub(r"^(hey\s+)?(jarvis|jervis)[,\s:]*", "", normalized).strip()
        t = re.sub(r"[,\.!?।]+$", "", t).strip()

        for pat in name_patterns:
            if pat in t or t == pat:
                if any(char in clean_text for char in ["म", "े", "र", "ा", "न", "ा", "म", "क", "्", "य", "ा"]):
                    reply = f"आपका नाम {self.user_name} है।"
                else:
                    reply = f"Aapka naam {self.user_name} hai."
                return {
                    "goal": "retrieve user name from profile",
                    "action": "GENERAL_QUESTION",
                    "intent": "PERSONAL_MEMORY",
                    "environment": "LOCAL",
                    "target": "UserIdentity",
                    "plan": [],
                    "speech_ack": reply,
                    "requires_confirmation": False,
                }
        return None

    def _check_general_knowledge(self, normalized: str, clean_text: str) -> Optional[Dict[str, Any]]:
        """Checks instant factual knowledge for static, non-time-sensitive queries."""
        t = re.sub(r"^(hey\s+)?(jarvis|jervis)[,\s:]*", "", normalized).strip()
        t = re.sub(r"[,\.!?।]+$", "", t).strip()

        if any(term in t for term in [
            "prime minister", "pm of india", "president of india", "president of the united states",
            "president", "current", "latest", "weather", "price", "version", "news", "today",
            "recent", "crash", "winner", "match", "election", "result", "schedule", "release",
            "भारत के प्रधानमंत्री", "भारत के राष्ट्रपति", "राष्ट्रपति", "प्रधानमंत्री", "वर्तमान", "आज", "मौसम"
        ]):
            return None

        for q_key, answer in KNOWLEDGE_BASE.items():
            if q_key == t or (len(q_key) > 6 and (q_key in t or t in q_key)):
                intent = "CURRENT_INFORMATION" if any(w in t for w in ["vartaman", "current", "वर्तमान"]) else "GENERAL_KNOWLEDGE"
                return {
                    "goal": f"answer knowledge query: {q_key}",
                    "action": "GENERAL_QUESTION",
                    "intent": intent,
                    "environment": "LOCAL",
                    "target": q_key,
                    "plan": [],
                    "speech_ack": answer,
                    "requires_confirmation": False,
                }
        return None

    def _call_llm_gateway(self, user_text: str, tools_schema: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Routes the request to the configured LLM gateway (OpenRouter first).

        Returns a decision dict, or None when no gateway is configured / all
        gateway calls failed — the caller then falls back to the offline
        semantic intent engine.
        """
        if self.llm_provider is not None:
            try:
                return self._call_provider(self.llm_provider, user_text, tools_schema)
            except Exception as e:
                logger.warning(f"{self.llm_provider.name} call failed ({e}), falling back.")

        if self.provider == "openai" and config.openai_api_key:
            try:
                return self._call_openai(user_text, tools_schema)
            except Exception as e:
                logger.warning(f"OpenAI call failed ({e}), falling back to Semantic Intent Engine.")

        if (self.provider == "antigravity" or self.provider == "gemini") and config.gemini_api_key:
            try:
                return self._call_gemini(user_text, tools_schema)
            except Exception as e:
                logger.warning(f"Gemini call failed ({e}), falling back to Semantic Intent Engine.")

        return None

    def _call_provider(self, provider: LLMProvider, user_text: str, tools_schema: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Normalizes a provider tool_call response into a JARVIS decision dict."""
        context_summary = self.memory.get_context_summary()
        profile_context = profile_manager.get_system_prompt_context()
        system = f"{JARVIS_SYSTEM_PROMPT}\n\n{profile_context}\n\nContext:\n{context_summary}"
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ]

        result = provider.tool_call(messages, tools_schema)
        source = getattr(provider, "name", "llm")

        if result.get("kind") == "tool_calls":
            plan = result["plan"]
            ack = "Bilkul, karta hoon."
            if any(p.get("tool") in ["search_web", "find_and_open_website", "search_in_chrome"] for p in plan):
                ack = config.search_interim_message
            env = "ONLINE" if any("website" in p.get("tool", "") or "search" in p.get("tool", "") for p in plan) else "LOCAL"
            return {
                "goal": f"execute tool call {plan[0]['tool']}",
                "action": "TOOL_EXECUTION",
                "intent": "COMMAND",
                "environment": env,
                "plan": plan,
                "speech_ack": ack,
                "requires_confirmation": False,
                # Marks this decision as LLM-originated so the final-response
                # step only runs for provider-made plans (avoids a redundant
                # second call when the gateway already failed).
                "llm_source": source,
            }

        content = (result.get("content") or "").strip()
        return {
            "goal": "conversational query",
            "action": "GENERAL_QUESTION",
            "intent": "GENERAL_KNOWLEDGE" if any(w in user_text.lower() for w in ["what", "who", "why", "how", "explain", "kya", "kaun"]) else "CONVERSATION",
            "environment": "LOCAL",
            "plan": [],
            "speech_ack": content,
            "requires_confirmation": False,
            "llm_source": source,
        }

    def generate_final_response(self, user_text: str, decision: Dict[str, Any], exec_report: Dict[str, Any]) -> Optional[str]:
        """Crafts the final natural spoken sentence from the executed tool result.

        Only runs when an LLM gateway is active AND the execution succeeded.
        Returns None (caller keeps the executor summary) on any failure or
        when disabled — JARVIS never depends on this call succeeding.
        """
        if not config.llm_final_response or self.llm_provider is None:
            return None
        if not exec_report or not exec_report.get("success"):
            return None
        # Only when the plan itself came from the LLM gateway. If the gateway
        # failed and the offline engine produced the plan, don't call it again.
        if decision.get("llm_source") != getattr(self.llm_provider, "name", None):
            return None
        try:
            result_summary = exec_report.get("spoken_summary") or exec_report.get("response") or "Done."
            system = (
                "You are JARVIS, the user's personal Windows AI assistant. "
                "Reply in ONE short, natural Hinglish sentence (Hindi + English, casual, friendly). "
                "No markdown, no emojis, no technical jargon. "
                "Example: 'Ho gaya, Desktop par Projects folder bana diya.' "
                "Never mention tools, APIs, or internal details."
            )
            user = f"User said: {user_text}\n\nAction result: {result_summary}\n\nReply naturally in one sentence."
            return self.llm_provider.chat([
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ])
        except Exception as e:
            logger.warning(f"Final response generation failed ({e}); using executor summary.")
            return None

    def _call_openai(self, user_text: str, tools_schema: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Calls OpenAI ChatCompletion with Tool Calling."""
        from openai import OpenAI
        client = OpenAI(api_key=config.openai_api_key)

        context_summary = self.memory.get_context_summary()
        profile_context = profile_manager.get_system_prompt_context()
        messages = [
            {"role": "system", "content": f"{JARVIS_SYSTEM_PROMPT}\n\n{profile_context}\n\nContext:\n{context_summary}"},
            {"role": "user", "content": user_text},
        ]

        response = client.chat.completions.create(
            model=config.openai_model,
            messages=messages,
            tools=tools_schema if tools_schema else None,
            tool_choice="auto" if tools_schema else None,
        )

        choice = response.choices[0]
        plan = []

        if choice.message.tool_calls:
            for i, tc in enumerate(choice.message.tool_calls, 1):
                try:
                    args = json.loads(tc.function.arguments)
                except Exception:
                    args = {}
                plan.append({
                    "step": i,
                    "tool": tc.function.name,
                    "args": args,
                    "description": f"Execute {tc.function.name}",
                })

            ack = "Right away."
            if any(p["tool"] in ["search_web", "find_and_open_website"] for p in plan):
                ack = config.search_interim_message

            env = "ONLINE" if any("website" in p["tool"] or "search" in p["tool"] for p in plan) else "LOCAL"
            return {
                "goal": f"execute tool call {plan[0]['tool']}",
                "action": "TOOL_EXECUTION",
                "intent": "COMMAND",
                "environment": env,
                "plan": plan,
                "speech_ack": ack,
                "requires_confirmation": False,
            }
        else:
            content = choice.message.content or ""
            return {
                "goal": "conversational query",
                "action": "GENERAL_QUESTION",
                "intent": "GENERAL_KNOWLEDGE" if any(w in user_text.lower() for w in ["what", "who", "why", "how", "explain", "kya", "kaun"]) else "CONVERSATION",
                "environment": "LOCAL",
                "plan": [],
                "speech_ack": content,
                "requires_confirmation": False,
            }

    def _call_gemini(self, user_text: str, tools_schema: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Calls Google Gemini with structured tool parsing."""
        import requests
        api_key = config.gemini_api_key
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"

        prompt = f"{JARVIS_SYSTEM_PROMPT}\n\n{profile_manager.get_system_prompt_context()}\n\nContext:\n{self.memory.get_context_summary()}\n\nUser request: {user_text}\nOutput JSON matching INTENT_EXTRACTION_PROMPT schema."
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"response_mime_type": "application/json"}
        }

        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        else:
            raise RuntimeError(f"Gemini API error: {resp.status_code} {resp.text}")

    def _handle_disambiguation_response(self, text: str, pending_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Resolves user's choice when selecting among ambiguous contacts."""
        matches = pending_data.get("matches", [])
        action_type = pending_data.get("action_type", "call")
        pending_msg = pending_data.get("pending_message", "")
        pending_subj = pending_data.get("pending_subject", "")

        candidate_names = []
        for c in matches:
            name = c.get("candidate") or c.get("name", "")
            if name:
                candidate_names.append(c)

        chosen_idx = resolve_contact_selection(text, candidate_names)
        chosen_contact = candidate_names[chosen_idx] if chosen_idx is not None else None

        if not chosen_contact:
            for c in matches:
                c_name_lower = (c.get("candidate") or c.get("name", "")).lower()
                if c_name_lower and (c_name_lower in text or any(alias in text for alias in c.get("aliases", []))):
                    chosen_contact = c
                    break

        if chosen_contact:
            contact_id = chosen_contact.get("id") or chosen_contact.get("contact_id")
            contact_name = chosen_contact.get("candidate") or chosen_contact.get("name")
            self.memory.set_resolved_contact({
                "id": contact_id,
                "name": contact_name,
                "phone": chosen_contact.get("phone", ""),
                "email": chosen_contact.get("email", ""),
            })

            if action_type == "call":
                return {
                    "goal": f"call {contact_name}",
                    "action": "CALL_CONTACT",
                    "intent": "CALL_CONTACT",
                    "environment": "BOTH",
                    "target": contact_name,
                    "plan": [{
                        "step": 1,
                        "tool": "call_contact",
                        "args": {"contact_id": contact_id, "contact_name": contact_name, "phone": chosen_contact.get("phone", "")},
                        "description": f"Call {contact_name}",
                    }],
                    "speech_ack": "Thik hai.",
                    "requires_confirmation": False,
                }
            elif action_type == "message":
                return {
                    "goal": f"send WhatsApp message to {contact_name}",
                    "action": "SEND_MESSAGE",
                    "intent": "MESSAGE_CONTACT",
                    "environment": "BOTH",
                    "target": contact_name,
                    "plan": [{
                        "step": 1,
                        "tool": "send_whatsapp",
                        "args": {
                            "contact_id": contact_id,
                            "contact": pending_data.get("recipient_requested") or contact_name,
                            "message": pending_msg,
                            "selected_contact": contact_name,
                            "skip_search": True,
                        },
                        "description": f"Send WhatsApp message to {contact_name}",
                    }],
                    "speech_ack": "Thik hai.",
                    "requires_confirmation": False,
                }
            elif action_type == "email":
                return {
                    "goal": f"send email to {contact_name}",
                    "action": "SEND_EMAIL",
                    "intent": "EMAIL_CONTACT",
                    "environment": "BOTH",
                    "target": contact_name,
                    "plan": [{
                        "step": 1,
                        "tool": "send_email",
                        "args": {"recipient_contact_id": contact_id, "to": contact_name, "subject": pending_subj, "body": pending_msg},
                        "description": f"Send email to {contact_name}",
                    }],
                    "speech_ack": f"Sending email to {contact_name}.",
                    "requires_confirmation": False,
                }

        return None

    def _semantic_intent_parse(self, text: str) -> Dict[str, Any]:
        """Comprehensive semantic intent router classifying goal, action, target, and environment."""
        t = text.lower().strip()
        t_clean = re.sub(r"^(wake\s+up\s+)?(hey\s+)?(jarvis|jervis)\b[,\s:]*", "", t, flags=re.IGNORECASE).strip()
        t_clean = re.sub(r"[,\.!?।]+$", "", t_clean).strip()

        if not t_clean:
            return {
                "goal": "wake greeting",
                "action": "WAKE",
                "intent": "WAKE",
                "environment": "LOCAL",
                "target": "JARVIS",
                "plan": [],
                "speech_ack": config.wake_greeting,
                "requires_confirmation": False,
            }

        # 1. Ambiguity Check: Bare "Game kholo" / "Koi game open karo"
        if re.fullmatch(r"^(?:koi\s+)?(?:game|gaming)\s+(?:kholo|open|open\s+karo|chalao|start|start\s+karo)$", t_clean):
            return {
                "goal": "clarify game intent (installed vs online)",
                "action": "CLARIFICATION",
                "intent": "CLARIFICATION",
                "target": "game",
                "environment": "UNKNOWN",
                "browser": "Chrome",
                "search_required": False,
                "plan": [],
                "speech_ack": "Computer mein installed game kholun ya online game website dhoondun?",
                "requires_confirmation": False,
            }

        # 2. Check for multi-clause splitters
        clauses = self._CLAUSE_SPLIT_RE.split(t_clean)
        # Original-case clauses so extracted entities (folder names, message
        # bodies, recipients) keep the capitalization the user actually used.
        orig_clean = re.sub(r"^(wake\s+up\s+)?(hey\s+)?(jarvis|jervis)\b[,\s:]*", "", text, flags=re.IGNORECASE).strip()
        orig_clean = re.sub(r"[,\.!?।]+$", "", orig_clean).strip()
        orig_clauses = self._CLAUSE_SPLIT_RE.split(orig_clean) if orig_clean else []
        plan = []
        step_num = 1
        initial_ack = "Bilkul, karta hoon."
        overall_intent = "COMMAND"
        overall_action = "TOOL_EXECUTION"
        overall_goal = t_clean
        overall_target = "Task"
        overall_env = "LOCAL"

        for idx, clause in enumerate(clauses):
            clause = clause.strip()
            if not clause:
                continue
            orig_clause = orig_clauses[idx].strip() if idx < len(orig_clauses) else clause

            step_data = self._parse_single_clause(clause, step_num, orig_clause=orig_clause)
            if step_data:
                if step_data.get("is_ambiguous"):
                    self.memory.set_pending_disambiguation({
                        "matches": step_data.get("matches", []),
                        "action_type": step_data.get("action_type", "call"),
                        "pending_message": step_data.get("pending_message", ""),
                        "pending_subject": step_data.get("pending_subject", ""),
                    })
                    return {
                        "goal": "clarify ambiguous target",
                        "action": "CLARIFICATION",
                        "intent": "CLARIFICATION",
                        "environment": step_data.get("environment", "LOCAL"),
                        "target": step_data.get("target", "Contact"),
                        "plan": [],
                        "speech_ack": step_data.get("ambiguity_prompt", "Kripya specify karein."),
                        "requires_confirmation": False,
                    }

                if "direct_response" in step_data:
                    return {
                        "goal": step_data.get("goal", "direct response"),
                        "action": step_data.get("action", "GENERAL_QUESTION"),
                        "intent": step_data.get("intent", "FILESYSTEM"),
                        "environment": step_data.get("environment", "LOCAL"),
                        "target": step_data.get("target", "System"),
                        "plan": [],
                        "speech_ack": step_data["direct_response"],
                        "requires_confirmation": False,
                    }

                if "step_plan" in step_data:
                    step = step_data["step_plan"]
                    plan.append(step)
                    step_num += 1

                    overall_goal = step_data.get("goal") or step.get("description") or overall_goal
                    overall_action = step_data.get("action") or overall_action
                    overall_target = step_data.get("target") or overall_target
                    clause_env = step_data.get("environment") or "LOCAL"

                    if overall_env == "LOCAL" and clause_env == "ONLINE":
                        overall_env = "ONLINE" if len(plan) == 1 else "BOTH"
                    elif overall_env == "ONLINE" and clause_env == "LOCAL":
                        overall_env = "BOTH"

                    if step_data.get("intent") in ["MESSAGE_CONTACT", "CALL_CONTACT", "EMAIL_CONTACT", "CODE_TASK", "FILESYSTEM", "WEB_SEARCH"]:
                        overall_intent = step_data["intent"]

                    if step.get("tool") == "find_and_open_website":
                        initial_ack = "Bilkul, main ek acchi online game website Chrome mein khol deta hoon."
                    elif step.get("tool") in ["search_web", "search_in_chrome", "search_google"]:
                        initial_ack = config.search_interim_message
                        overall_intent = "WEB_SEARCH"
                    elif step.get("tool") == "call_contact":
                        cname = step["args"].get("contact_name", "contact")
                        initial_ack = f"{cname} ko call kar raha hoon."
                        overall_intent = "CALL_CONTACT"
                    elif step.get("tool") in ["send_whatsapp", "send_whatsapp_message"]:
                        cname = step["args"].get("contact") or step["args"].get("contact_id") or "contact"
                        initial_ack = "Bilkul, bhej raha hoon."
                        overall_intent = "MESSAGE_CONTACT"
                    elif step.get("tool") == "send_email":
                        overall_intent = "EMAIL_CONTACT"
                    elif step.get("tool") in ["open_application", "open_chrome"]:
                        aname = step["args"].get("name") or ("Chrome" if step.get("tool") == "open_chrome" else "app")
                        initial_ack = f"{aname} khol raha hoon."
                    elif step.get("tool") in ["open_website", "open_website_in_chrome"]:
                        tname = step["args"].get("target") or step["args"].get("url") or "website"
                        initial_ack = f"{tname} khol raha hoon."
                    elif step.get("tool") in ["create_folder"]:
                        fname = step["args"].get("name") or "folder"
                        initial_ack = f"Bilkul, {fname} folder bana raha hoon."

        if len(plan) > 1:
            overall_intent = "MULTI_STEP_TASK"
            overall_action = "MULTI_STEP_TASK"
            overall_env = "BOTH"

        if plan:
            return {
                "goal": overall_goal,
                "action": overall_action,
                "intent": overall_intent,
                "target": overall_target,
                "environment": overall_env,
                "browser": "Chrome",
                "search_required": any(p.get("tool") in ["search_web", "find_and_open_website", "search_in_chrome"] for p in plan),
                "plan": plan,
                "speech_ack": initial_ack,
                "requires_confirmation": any(p.get("requires_confirmation") for p in plan),
            }

        # If question-like input and no tools matched, search the web
        search_first_question = self._should_search_first(t_clean, text)
        is_question = any(t_clean.startswith(w) for w in ["what", "who", "how", "why", "when", "where", "explain", "kya", "kaise", "kab", "kahan", "kaun"]) or any(char in text for char in ["कौन", "क्या", "कैसे", "कहाँ", "कब"])
        if is_question or search_first_question:
            should_use_current = search_first_question or any(kw in t_clean for kw in CURRENT_INFO_KEYWORDS)
            return {
                "goal": f"search information for {text.strip()}",
                "action": "SEARCH_WEB",
                "intent": "CURRENT_INFORMATION" if should_use_current else "WEB_SEARCH",
                "environment": "ONLINE",
                "target": text.strip(),
                "browser": "Chrome",
                "search_required": True,
                "plan": [{
                    "step": 1,
                    "tool": "search_web",
                    "args": {"query": text.strip(), "is_current_info": should_use_current},
                    "description": f"Search web for '{text.strip()}'",
                }],
                "speech_ack": config.search_interim_message,
                "requires_confirmation": False,
            }

        return {
            "goal": "understand conversation",
            "action": "GENERAL_QUESTION",
            "intent": "CONVERSATION",
            "environment": "LOCAL",
            "target": t_clean,
            "plan": [],
            "speech_ack": f"I understood: {t_clean}. How can I assist further?",
            "requires_confirmation": False,
        }

    def _should_search_first(self, t_clean: str, original_text: str) -> bool:
        """Returns true for factual or time-sensitive questions that should be answered from live web data."""
        q = (t_clean or "").lower()
        if not q:
            return False

        has_office_term = any(term in q for term in [
            "president", "prime minister", "pm ", "minister", "rashtra pati", "rashtrapati",
            "prasident", "president of", "prime minister of", "राष्ट्रपति", "प्रधानमंत्री"
        ])
        has_changing_fact = any(term in q for term in [
            "current", "latest", "today", "recent", "weather", "price", "version", "news",
            "winner", "match", "score", "schedule", "release", "crash", "election", "stock",
            "वर्तमान", "आज", "ताज़ा", "ताजा", "मौसम", "कीमत", "नया", "नवीनतम"
        ])
        is_question_like = any(q.startswith(prefix) for prefix in [
            "what", "who", "which", "when", "where", "why", "how", "kya", "kaun", "kab", "kahan", "kaise",
        ]) or any(char in original_text for char in ["कौन", "क्या", "कैसे", "कहाँ", "कब", "आज", "मौसम"])
        return (is_question_like and (has_office_term or has_changing_fact)) or "google par" in q or "search" in q or "internet" in q

    # Location words that must never be treated as person/recipient names
    _LOCATION_WORDS = frozenset([
        "desktop", "documents", "document", "downloads", "download",
        "folder", "folders", "file", "files", "directory", "vs code", "vscode",
        "mein", "me", "pe", "par", "andar", "wala", "wali",
    ])

    # Splits a spoken multi-command into independent action clauses.  Applied to
    # both the lowercased and the original-case text so extracted entities
    # (folder names, message bodies, recipient names) keep the user's case.
    _CLAUSE_SPLIT_RE = re.compile(
        r",?\s*(?:then|phir|aur\s+phir|and\s+then|and\s+after\s+that|after\s+that|next|also)\s+"
        r"|,\s*and\s+(?=(?:open|close|send|launch|start|kholo)\s)"
        r"|\band\s+(?=(?:open|close|send|launch|start|kholo)\s)",
        re.IGNORECASE,
    )

    # Trailing action-verb words that Pattern 6/8 may capture as part of the
    # message content (e.g. "Hi message send" → "Hi").  We strip them only
    # when they appear at the very end of the extracted message and a clear
    # send/action verb follows them.
    _TRAILING_ACTION_RE = re.compile(
        r"\s+(?:message\s+send\s+kar\s+do|send\s+kar\s+do|send\s+karo|send\s+kar"
        r"|bhej\s+do|bhejo|bhej\s+de|bhejna"
        r"|message\s+kar\s+do|message\s+karo|message\s+bhej\s+do"
        r"|message|karo|kar\s+do|bhej\s+de)\s*$",
        re.IGNORECASE,
    )

    @classmethod
    def _strip_message_action_words(cls, message: str) -> str:
        """Remove trailing action-verb phrases from an extracted message body.

        For 'Gokul ko Hi message send kar do' the raw extracted message is
        'Hi message' because Pattern 6 captures everything between 'ko' and
        the last verb phrase.  This helper strips the trailing action words
        so the final message is just 'Hi'.
        """
        if not message:
            return message
        return cls._TRAILING_ACTION_RE.sub("", message).strip()

    def _extract_generic_message(self, text: str) -> Optional[Dict[str, str]]:
        """Extracts (contact, message, channel) from natural Hindi/Hinglish/English message commands.

        Critical design rule: For multi-word names like 'Radhe Shyam', we must use the LAST
        occurrence of the boundary word 'ko' as the name/message separator, not the first one.
        All patterns that involve 'ko' use a greedy match (.+) for the name part so that
        'Radhe Shyam ko Hi bhej do' correctly gives contact='Radhe Shyam', message='Hi'.
        """
        c = (text or "").strip()
        c = re.sub(r"^(?:open\s+whatsapp\s*[,:]?\s*)", "", c, flags=re.IGNORECASE).strip()
        # Defensive: strip trailing punctuation so every caller (voice STT,
        # console, tests) behaves the same way as the production parser.
        c = re.sub(r"[,\.!?।]+$", "", c).strip()

        # --- PRONOUN PATTERNS (usko, unko, isko, ise, unhe) ---
        # "usko Hi bhej do" / "usko message karo ki <msg>" / "unko bol do <msg>"
        m_pro = re.search(
            r"^(usko|unko|use|ise|unhe|isko)\s+"
            r"(?:(?:whatsapp\s+pe\s+|whatsapp\s+par\s+)?)"
            r"(?:message\s+(?:karo|kar\s+do|bhejo)\s+(?:ki\s+)?"
            r"|bolo\s+(?:ki\s+)?|bol\s+do\s+(?:ki\s+)?)?"
            r"(.+?)\s*"
            r"(?:(?:send\s+kar\s+do|send\s+karo|send\s+kar|bhej\s+do|bhejo|bhej\s+de|bhejna|message\s+kar\s+do|message\s+karo))?$",
            c, re.IGNORECASE
        )
        if m_pro:
            msg = m_pro.group(2).strip()
            msg = re.sub(
                r"\s+(?:send\s+kar\s+do|send\s+karo|send\s+kar|bhej\s+do|bhejo|bhej\s+de|bhejna|message\s+kar\s+do|message\s+karo)$",
                "", msg, flags=re.IGNORECASE
            ).strip()
            if msg:
                return {"contact": m_pro.group(1).strip(), "message": msg, "channel": "whatsapp"}

        # --- LOCATION WORD GUARD ---
        # Words like 'desktop', 'documents', 'vs code', etc. should never be
        # treated as a contact name.  We check the text AFTER pronoun patterns
        # (pronouns like 'usko' are always valid).
        first_two_words = c.split()[:2]
        if any(w.casefold() in self._LOCATION_WORDS for w in first_two_words):
            return None

        # --- ENGLISH PATTERNS ---
        # Pattern 1: "send <name> a message saying <msg>"
        m1 = re.search(
            r"^send\s+([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)\s+a\s+message\s+(?:saying|that)\s+(.+)$",
            c, re.IGNORECASE
        )
        if m1:
            return {"contact": m1.group(1).strip(), "message": m1.group(2).strip(), "channel": "whatsapp"}

        # Pattern 2: "send message to <name> saying <msg>" / "send a message to <name>: <msg>"
        m2 = re.search(
            r"^send\s+(?:a\s+)?message\s+to\s+([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)\s+(?:saying|that|ki)?\s*:?\s*(.+)$",
            c, re.IGNORECASE
        )
        if m2:
            return {"contact": m2.group(1).strip(), "message": m2.group(2).strip(), "channel": "whatsapp"}

        # Pattern 3: English "message <name> saying/that <msg>" (explicit conjunction)
        m3 = re.search(
            r"^message\s+([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)\s+(?:saying|that|ki)\s+(.+)$",
            c, re.IGNORECASE
        )
        if m3:
            return {"contact": m3.group(1).strip(), "message": m3.group(2).strip(), "channel": "whatsapp"}

        # Pattern 3a: English "send <msg> to <name>" ("Send Hi to Ayush.")
        # Lazy message capture keeps the whole trailing phrase as the recipient
        # so multi-word names ("Radhe Shyam") still work.
        m3a = re.search(
            r"^send\s+(.+?)\s+to\s+([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)$",
            c, re.IGNORECASE
        )
        if m3a:
            contact = m3a.group(2).strip()
            msg = m3a.group(1).strip()
            if contact and msg and len(contact.split()) <= 5 and "to" not in msg.split():
                return {"contact": contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        # Pattern 3b: "<name> ko hello send kar do" / "<name> ko hi bhej do" on WhatsApp explicitly
        m3b = re.search(
            r"^([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)\s+ko\s+"
            r"(?:whatsapp\s+pe\s+|whatsapp\s+par\s+)"
            r"(.+?)\s*(?:bhej\s+do|send\s+karo|send\s+kar\s+do|bhejo|bhejna|bhej\s+de)?$",
            c, re.IGNORECASE
        )
        if m3b:
            msg = m3b.group(2).strip()
            msg = re.sub(
                r"\s+(?:bhej\s+do|send\s+karo|send\s+kar\s+do|bhejo|bhejna|bhej\s+de)$",
                "", msg, flags=re.IGNORECASE
            ).strip()
            if msg:
                return {"contact": m3b.group(1).strip(), "message": msg, "channel": "whatsapp"}

        # --- HINDI / HINGLISH PATTERNS (using greedy match on name to handle multi-word names) ---

        # Pattern 4: "<name> ko bolo <msg>" / "<name> ko bol do <msg>" / "<name> ko keh do ki <msg>"
        # "<name> ko kahna <msg>"
        # Uses greedy (.+) for name so "Radhe Shyam ko bol do..." -> name="Radhe Shyam"
        m4 = re.search(
            r"^(.+)\s+ko\s+(?:bolo|bol\s+do|bolna|kahna|keh\s+do|kehna|kehte|kehta)\s+(?:ki\s+)?(.+)$",
            c, re.IGNORECASE
        )
        if m4:
            contact = m4.group(1).strip()
            msg = m4.group(2).strip()
            if contact and msg and len(contact.split()) <= 5:
                return {"contact": contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        # Pattern 5: "<name> ko <msg> message kar do" / "<name> ko <msg> message karo"
        # KEY FIX: This pattern covers "Radhe Shyam ko Hi message kar do" where msg comes BEFORE the verb.
        # Uses greedy (.+) for name, then LAST 'ko' is the boundary.
        # Strategy: match everything before the LAST 'ko <msg> message-verb' sequence.
        m5 = re.search(
            r"^(.+)\s+ko\s+(.+?)\s+(?:message\s+kar\s+do|message\s+karo|message\s+kar\s+dijiye|message\s+bhej\s+do)$",
            c, re.IGNORECASE
        )
        if m5:
            contact = m5.group(1).strip()
            msg = m5.group(2).strip()
            # Reject if msg itself contains 'ko' suggesting wrong boundary (e.g. captured too little)
            if contact and msg and len(contact.split()) <= 5 and "ko" not in msg.split():
                return {"contact": contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        # Pattern 6: "<name> ko <msg> bhej do" / "<name> ko <msg> send karo" (GREEDY NAME)
        # "Radhe Shyam ko Hi bhej do" -> name="Radhe Shyam", msg="Hi"
        # "Anshu ko Good Morning bhej do" -> name="Anshu", msg="Good Morning"
        m6 = re.search(
            r"^(.+)\s+ko\s+(.+?)\s+(?:send\s+kar\s+do|send\s+karo|send\s+kar|bhej\s+do|bhejo|bhej\s+de|bhejna)(?:\s+whatsapp\s+pe|\s+whatsapp\s+par)?$",
            c, re.IGNORECASE
        )
        if m6:
            contact = m6.group(1).strip()
            msg = m6.group(2).strip()
            if contact and msg and len(contact.split()) <= 5:
                return {"contact": contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        # Pattern 7: "<name> ko message karo ki <msg>" / "<name> ko message kar do ki <msg>"
        # GREEDY NAME: handles multi-word names
        m7 = re.search(
            r"^(.+)\s+ko\s+message\s+(?:karo|kar\s+do|bhejo|kar\s+dijiye)\s+(?:ki\s+)?(.+)$",
            c, re.IGNORECASE
        )
        if m7:
            contact = m7.group(1).strip()
            msg = m7.group(2).strip()
            if contact and msg and len(contact.split()) <= 5:
                return {"contact": contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        # Pattern 8: Relationship-word stripping then name + ko + msg
        # "Anshu bhaiya ko good morning bhej do" -> contact="Anshu", message="good morning"
        # "Raj bhai ko Hi bhejo" -> contact="Raj", message="Hi"
        m8_raw = re.search(
            r"^([a-zA-Z\u0900-\u097F][a-zA-Z\u0900-\u097F\s]*)\s+ko\s+(.+?)\s+(?:send\s+kar\s+do|send\s+karo|send\s+kar|bhej\s+do|bhejo|bhej\s+de|bhejna|message\s+kar\s+do|message\s+karo)$",
            c, re.IGNORECASE
        )
        if m8_raw:
            raw_contact = m8_raw.group(1).strip()
            msg = m8_raw.group(2).strip()
            # Strip relationship/honorific suffix words from the end of the contact name
            rel_words = r"\s+(?:bhaiya|bhai|didi|uncle|aunty|ji|sahab|madam|sir|bro|sis)$"
            clean_contact = re.sub(rel_words, "", raw_contact, flags=re.IGNORECASE).strip()
            if clean_contact and msg:
                return {"contact": clean_contact, "message": self._strip_message_action_words(msg), "channel": "whatsapp"}

        return None

    def _extract_writing_request(self, text: str) -> Optional[Dict[str, Any]]:
        c = (text or "").lower().strip()
        if "notepad" not in c:
            return None
        topic = "General Notes"
        if "apology" in c or "sorry" in c:
            topic = "Apology Email Draft"
        elif "leave" in c or "chhutti" in c:
            topic = "Leave Application"
        elif "write" in c or "likho" in c:
            topic = re.sub(r"^(.*notepad.*?(?:write|likho)\s+)", "", c).strip()
            topic = topic.title() if topic else "Draft"
        return {
            "topic": topic,
            "language": "Hindi" if any(w in c for w in ["hindi", "हिंदी"]) else "English",
            "length": "medium",
            "research_required": False,
            "save_required": False,
            "content": self._build_notepad_content(topic, "English", "medium"),
        }

    def _build_notepad_content(self, topic: str, language: str, length: str) -> str:
        topic_text = (topic or "General Topic").strip()
        if "apolog" in topic_text.lower() or "sorry" in topic_text.lower():
            return (
                "Subject: Apology and Regret\n\n"
                "Dear Sir/Madam,\n\n"
                "I am writing to sincerely apologize for the recent issue and the inconvenience it has caused. "
                "I understand the concern it may have created and regret the impact it has had on your time and trust.\n\n"
                "I take full responsibility for the situation and am committed to correcting the matter with care and professionalism. "
                "I appreciate your patience and understanding.\n\n"
                "Thank you for your consideration.\n\n"
                "Sincerely,\n"
                f"{self.user_name}"
            )
        return f"{topic_text}\n\nNotes created by JARVIS for {self.user_name}."

    def _filesystem_location(self, text: str, last: bool = False) -> Optional[str]:
        words = re.findall(r"\b(desktop|documents?|downloads?)\b", text, flags=re.IGNORECASE)
        if not words:
            return None
        chosen = words[-1] if last else words[0]
        return "Documents" if chosen.lower().startswith("doc") else ("Downloads" if chosen.lower().startswith("down") else "Desktop")

    def _clean_filesystem_target(self, text: str) -> str:
        """Strips instruction words from a folder/file name while preserving the
        original case of the real name.

        Covers Hinglish ('Gokul naam ka folder bana do' → 'Gokul') and English
        phrasings ('Make a folder named Gokul', 'make a folder name of Gokul',
        'Create a folder with the name Gokul' → 'Gokul').  Instruction words are
        never part of the actual name.
        """
        value = (text or "").strip()
        if not value:
            return value
        # NOTE: 'jarvis' is intentionally NOT a stopword here. A leading wake
        # word is already removed upstream; a mid-sentence 'jarvis' in a folder
        # command (e.g. "Desktop par JARVIS naam ka folder bana do") is the
        # actual folder name and must be preserved.
        value = re.sub(r"\b(?:please|ek|a|an|the)\b", " ", value, flags=re.IGNORECASE)
        value = re.sub(r"\b(?:desktop|documents?|downloads?)\b\s*(?:par|pe|mein|me|se|ka|ke|ki|wala|wali)?", " ", value, flags=re.IGNORECASE)
        value = re.sub(r"\b(?:folder|folders|file|files|directory|dir)\b", " ", value, flags=re.IGNORECASE)
        # Instruction words — both Hindi/Hinglish ('naam ka/se', 'bana do',
        # 'hata do') and English ('named', 'called', 'titled', 'name of',
        # 'make a folder for/of', 'create a folder with the name').  None of
        # these belong inside the actual folder/file name.
        value = re.sub(
            r"\b(?:naam(?:\s+(?:ka|ke|ki|se))?|ka\s+naam|rename\s+karke|rename|create|make|named|called|titled|having|name|of|for|with|bana(?:\s+do|\s+karo)?|delete|hata(?:\s+do|\s+karo)?|remove|erase|move|copy|open|kholo|find|locate|search|kaha(?:\s+hai)?|kahan(?:\s+hai)?|kar\s+do|karo|do|ko|ka|ke|ki|mein|me|par|pe|se|wala|wali|andar|isme|is\s+mein)\b",
            " ",
            value,
            flags=re.IGNORECASE,
        )
        return re.sub(r"\s+", " ", value).strip(" .,-")

    def _extract_filesystem_request(self, text: str) -> Optional[Dict[str, Any]]:
        value = (text or "").casefold().strip()
        if not value:
            return None
        if any(marker in value for marker in ("vs code", "vscode", "hello world", "python program", "notepad")):
            return None
        file_markers = ("file", "pdf", "docx", "pptx", "xlsx", "resume", "report")
        folder_markers = ("folder", "directory", "desktop", "documents", "downloads", "isme", "is folder")
        action = None
        if re.search(r"\b(?:create|make|bana(?:\s+do|\s+karo)?|banaye)\b", value):
            action = "CREATE"
        elif re.search(r"\b(?:delete|remove|erase|hata(?:\s+do|\s+karo)?)\b", value):
            action = "DELETE"
        elif "rename" in value or "ka naam" in value:
            action = "RENAME"
        elif re.search(r"\b(?:move|shift)\b", value):
            action = "MOVE"
        elif re.search(r"\bcopy\b", value):
            action = "COPY"
        elif re.search(r"\b(?:find|locate|kaha|kahan)\b", value):
            action = "FIND"
        elif re.search(r"\b(?:kaun[ -]?kaun|kya hai|andar kya)\b", value):
            action = "LIST"
        elif re.search(r"\b(?:open|kholo)\b", value):
            action = "OPEN"
        if not action or not (any(marker in value for marker in file_markers + folder_markers) or action in {"CREATE", "DELETE", "RENAME", "MOVE", "COPY", "FIND", "LIST"}):
            return None

        target_type = "FILE" if any(marker in value for marker in file_markers) or re.search(r"\.[a-z0-9]{2,5}\b", value) else "FOLDER"
        location = self._filesystem_location(value)
        destination = self._filesystem_location(value, last=True) if action in {"MOVE", "COPY"} else None
        task = {
            "action": action,
            "target_type": target_type,
            # Clean from the ORIGINAL text so real names keep their case
            # ("Desktop par Gokul naam ka folder bana do" → "Gokul").
            "target_name": self._clean_filesystem_target(text),
            "location": location,
            "destination": destination,
            "new_name": None,
            "state": FilesystemTaskState.UNDERSTANDING.value,
        }
        # Return the task even with an empty target name; the handler resolves
        # context (e.g. "JARVIS folder delete kar do" loses 'jarvis' to the wake
        # word strip and arrives as "folder delete kar do").
        return task

    def _prepare_filesystem_action(self, task: Dict[str, Any], candidate: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        action = task["action"]
        target_type = task["target_type"]
        name = task.get("target_name") or "folder"
        location = task.get("location") or "Desktop"

        if action == "CREATE":
            if target_type == "FILE":
                return {
                    "goal": f"create {name} file",
                    "action": "CREATE_FILE",
                    "intent": "FILESYSTEM",
                    "environment": "LOCAL",
                    "target": name,
                    "step_plan": {"step": 1, "tool": "create_file", "args": {"filepath": name, "location": location}, "description": f"Create {name} file"}
                }
            create_args = {"name": name, "location": location}
            # "Ek aur bana do" → auto-pick a safe unique name like "Projects (2)"
            if task.get("unique"):
                create_args["unique"] = True
            return {
                "goal": f"create {name} folder",
                "action": "CREATE_FOLDER",
                "intent": "FILESYSTEM",
                "environment": "LOCAL",
                "target": name,
                "step_plan": {"step": 1, "tool": "create_folder", "args": create_args, "description": f"Create {name} folder"}
            }
        if action == "LIST":
            return {
                "goal": f"list {location}",
                "action": "OPEN_FOLDER",
                "intent": "FILESYSTEM",
                "environment": "LOCAL",
                "target": location,
                "step_plan": {"step": 1, "tool": "list_directory", "args": {"location": location}, "description": f"List {location}"}
            }
        if action == "DELETE":
            path_val = (candidate or {}).get("path") or name
            tool = "delete_file" if target_type == "FILE" else "delete_folder"
            needs_confirmation = target_type == "FILE" or not bool((candidate or {}).get("is_empty"))
            step = {"step": 1, "tool": tool, "args": {"path": path_val, "filepath": path_val, "_confirmed": True}, "description": f"Delete {name}"}
            if needs_confirmation:
                task["state"] = FilesystemTaskState.AWAITING_CONFIRMATION.value
                prompt = f"{name} {'folder mein files bhi hain' if target_type == 'FOLDER' else 'file'} . Kya main ise delete kar du?"
                self.memory.set_pending_confirmation({"kind": "filesystem", "plan": [step]}, prompt)
                return {"direct_response": prompt, "intent": "FILESYSTEM", "environment": "LOCAL", "target": name, "goal": f"delete {name}"}
            return {
                "goal": f"delete {name} {target_type.lower()}",
                "action": "DELETE_FILE" if target_type == "FILE" else "DELETE_FOLDER",
                "intent": "FILESYSTEM",
                "environment": "LOCAL",
                "target": name,
                "step_plan": step
            }
        return {
            "goal": f"{action.lower()} {name}",
            "action": "OPEN_FOLDER" if target_type == "FOLDER" else "OPEN_FILE",
            "intent": "FILESYSTEM",
            "environment": "LOCAL",
            "target": name,
            "step_plan": {"step": 1, "tool": "open_folder" if target_type == "FOLDER" else "open_file", "args": {"path": (candidate or {}).get("path") or name}, "description": f"Open {name}"}
        }

    def _handle_filesystem_request(self, text: str, step_num: int) -> Optional[Dict[str, Any]]:
        task = self._extract_filesystem_request(text)
        if not task:
            return None
        # Context fallback: a leading folder name may have been stripped as the
        # wake word ("JARVIS folder delete kar do" → "folder delete kar do").
        # When the target name is empty, use the folder JARVIS last touched.
        if not task.get("target_name") and task["action"] != "CREATE":
            last_folder = self.memory.get_entity("last_folder")
            if last_folder:
                task["target_name"] = Path(last_folder).name
            else:
                return None
        if task["action"] == "CREATE":
            # "Ek aur bana do" / "doosra bana do" → derive a unique name from the last created folder
            tname = (task.get("target_name") or "").strip()
            if not tname or tname.casefold() in {"ek aur", "aur", "doosra", "another", "one more", "ek", "a new one"}:
                last_folder = self.memory.get_entity("last_folder")
                if last_folder:
                    task["target_name"] = f"{Path(last_folder).name} (2)"
                    task["unique"] = True
            if not task.get("target_name"):
                # "Ek folder bana do" with no name and no context → clarify, don't invent.
                return {"direct_response": "Folder ka naam bataiye.", "intent": "FILESYSTEM", "environment": "LOCAL"}
            return self._prepare_filesystem_action(task)
        if task["action"] == "LIST":
            return self._prepare_filesystem_action(task)

        finder = find_files_by_name if task["target_type"] == "FILE" else find_folders_by_name
        task["state"] = FilesystemTaskState.SEARCHING_FILESYSTEM.value
        candidates = finder(task.get("target_name", ""), scope=task.get("location"), current_location=self.memory.get_entity("last_folder"), max_results=5)
        task["candidates"] = candidates

        if task["action"] == "FIND":
            return self._prepare_filesystem_action(task)
        if not candidates:
            return {"direct_response": f"Mujhe {task.get('target_name')} naam ka {task['target_type'].lower()} nahi mila.", "intent": "FILESYSTEM", "environment": "LOCAL"}
        if len(candidates) > 1:
            task["state"] = FilesystemTaskState.AWAITING_SELECTION.value
            self.memory.set_pending_filesystem_task(task)
            return {"direct_response": build_filesystem_disambiguation_prompt(task.get("target_name", ""), task["target_type"], candidates), "intent": "FILESYSTEM", "environment": "LOCAL"}

        return self._prepare_filesystem_action(task, candidates[0])

    def _continue_filesystem_task(self, task: Dict[str, Any], selected_index: int) -> Dict[str, Any]:
        candidates = task.get("candidates", [])
        if not (0 <= selected_index < len(candidates)):
            return {"goal": "folder selection failed", "action": "CLARIFICATION", "intent": "FILESYSTEM", "environment": "LOCAL", "plan": [], "speech_ack": "Selection samajh nahi aayi.", "requires_confirmation": False}
        prepared = self._prepare_filesystem_action(task, candidates[selected_index])
        if "direct_response" in prepared:
            return {"goal": prepared.get("goal"), "action": "CONFIRMATION_REQUIRED", "intent": "FILESYSTEM", "environment": "LOCAL", "plan": [], "speech_ack": prepared["direct_response"], "requires_confirmation": True}
        return {"goal": prepared.get("goal"), "action": prepared.get("action"), "intent": "COMMAND", "environment": "LOCAL", "plan": [prepared["step_plan"]], "speech_ack": "Theek hai.", "requires_confirmation": False}

    def _looks_like_new_command(self, text: str) -> bool:
        norm = text.lower().strip()
        return any(norm.startswith(p) for p in ["open", "search", "call", "send", "bluetooth", "chrome", "create", "delete", "jarvis"])

    def _extract_website_target(self, text: str) -> Optional[str]:
        """Extracts website entity name, domain, or full URL from spoken phrases."""
        c = (text or "").strip().casefold()
        if not c or any(word in c for word in ("search ", " search", "dhoondo")):
            return None
        if c in {"chrome", "open chrome", "chrome kholo", "chrome open karo", "browser", "open browser"}:
            return None

        # If generic placeholder like "koi website open karo" or "any website"
        if any(w in c for w in ["koi website", "koi bhi website", "any website", "koi site"]):
            return None

        # If user explicitly said "app" (e.g. "spotify app kholo", "whatsapp app kholo"), don't treat as website
        if "app" in c and not any(w in c for w in ["web", "website", "site", "online", "chrome", "browser", "pe le chalo"]):
            return None

        # 1. Full URL / Domain check
        direct = re.search(r"(?:https?://|www\.)[^\s]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s]*)?", c)
        if direct and any(word in c for word in ("open", "kholo", "website", "chrome", "le chalo", "chalao", "pe", "par")):
            return direct.group(0).strip(" ,.")

        # 2. Chrome prefix / suffix phrases (e.g. "Chrome mein StrangerTalk kholo", "Chrome mein GitHub open karo")
        chrome_match = re.search(r"^(?:chrome|browser)(?:\s+(?:mein|me|par|pe))?\s+(.+?)(?:\s+(?:kholo|open(?:\s+karo)?|website\s+kholo|le\s+chalo|chalao))$", c)
        if chrome_match:
            candidate = re.sub(r"\b(?:website|site)\b", "", chrome_match.group(1)).strip()
            if candidate and not any(w in candidate for w in ["koi", "any", "website", "site", "game"]):
                return candidate

        # 3. Direct website opening phrases (e.g. "StrangerTalk kholo", "GitHub open kar do", "ChatGPT kholo", "Spotify pe le chalo", "Canva kholo")
        open_match = re.search(r"^(?:open\s+)?(.+?)(?:\s+(?:website|site))?\s+(?:kholo|open(?:\s+karo)?|open\s+kar\s+do|pe\s+le\s+chalo|chalao|khol\s+do)$", c)
        if open_match:
            candidate = re.sub(r"\b(?:website|site)\b", "", open_match.group(1)).strip()
            if candidate.startswith(("chrome mein ", "chrome me ", "chrome par ", "chrome pe ")):
                candidate = re.sub(r"^chrome\s+(?:mein|me|par|pe)\s+", "", candidate).strip()
            if candidate and not any(w in candidate for w in ["koi", "any", "website", "site", "game"]):
                local_only_apps = {"notepad", "calculator", "calc", "paint", "terminal", "powershell", "cmd", "explorer", "file explorer", "settings"}
                if candidate in local_only_apps and "website" not in c and "site" not in c:
                    return None
                return candidate

        # 4. Registered website direct name check
        for site_name, site_data in website_registry.registry.items():
            if site_name.lower() in c or any(alias.lower() in c for alias in site_data.get("aliases", [])):
                if any(w in c for w in ["kholo", "open", "launch", "chalao", "le chalo", "khol do"]):
                    return site_name.lower()

        return None

    def _parse_single_clause(self, clause: str, step_num: int, orig_clause: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Parses an individual action clause into a structured tool plan.

        `clause` is the lowercased text used for matching; `orig_clause` is the
        same clause in the user's original capitalization and is used for entity
        extraction so folder names and message bodies keep their case.
        """
        c = clause.lower().strip()
        oc = (orig_clause or clause).strip()
        context = {"last_resolved_contact": self.memory.get_resolved_contact()}

        # 1. Goal-driven Search & Open Website (e.g. "Mujhe online game play karna hai, koi acchi website open karo")
        if any(kw in c for kw in ["online game", "game play karna", "game khelna hai", "online gaming", "game website", "gaming website"]):
            return {
                "goal": "play an online game",
                "action": "FIND_AND_OPEN_WEBSITE",
                "target": "online games",
                "environment": "ONLINE",
                "browser": "Chrome",
                "step_plan": {
                    "step": step_num,
                    "tool": "find_and_open_website",
                    "args": {"goal": "play an online game", "category": "games"},
                    "description": "Find and open online game website in Chrome",
                }
            }

        # 2. Open a local FOLDER in VS Code ("Projects naam ka folder VS Code mein open kar do")
        #    MUST be checked before the code-writing VS Code branch below, otherwise
        #    the folder command is misread as a request to create hello.py.
        if ("folder" in c or "directory" in c) and any(w in c for w in ["vs code", "vscode", "visual studio code"]) and any(w in c for w in ["open", "kholo", "khol", "chalao"]):
            m_vs_folder = re.search(
                r"^(?:vs\s+code|vscode)\s+(?:mein|me|par|pe)?\s*(.+?)\s+folder\s+(?:open|kholo|open\s+karo|open\s+kar\s+do)$"
                r"|^(.+?)\s+folder\s+(?:vs\s+code|vscode)\s+(?:mein|me|par|pe)?\s*(?:open|kholo|open\s+karo|open\s+kar\s+do)$",
                c,
            )
            if m_vs_folder:
                folder_name = (m_vs_folder.group(1) or m_vs_folder.group(2) or "").strip()
                folder_name = re.sub(r"\b(?:naam\s+ka|ka|name|wala|wali|the|a|an)\b", " ", folder_name)
                folder_name = re.sub(r"\s+", " ", folder_name).strip()
                if folder_name:
                    return {
                        "goal": f"open {folder_name} folder in VS Code",
                        "action": "OPEN_FOLDER_IN_VSCODE",
                        "intent": "FILESYSTEM",
                        "target": folder_name,
                        "environment": "LOCAL",
                        "step_plan": {
                            "step": step_num,
                            "tool": "open_folder_in_vscode",
                            "args": {"name": folder_name},
                            "description": f"Open {folder_name} folder in VS Code",
                        },
                    }

            # "JARVIS folder VS Code mein open kar do" — the leading 'jarvis'
            # wake word is stripped upstream, leaving "folder VS Code mein open
            # kar do" with no name. Fall back to the folder JARVIS just created.
            if re.search(
                r"^folder\s+(?:vs\s+code|vscode|visual\s+studio\s+code)\s+(?:mein|me|par|pe)?\s*(?:open|kholo|open\s+karo|open\s+kar\s+do)$",
                c,
            ):
                last_folder = self.memory.get_entity("last_folder")
                if last_folder:
                    return {
                        "goal": f"open {Path(last_folder).name} folder in VS Code",
                        "action": "OPEN_FOLDER_IN_VSCODE",
                        "intent": "FILESYSTEM",
                        "target": Path(last_folder).name,
                        "environment": "LOCAL",
                        "step_plan": {
                            "step": step_num,
                            "tool": "open_folder_in_vscode",
                            "args": {"name": Path(last_folder).name, "path": last_folder},
                            "description": f"Open {Path(last_folder).name} folder in VS Code",
                        },
                    }

        # 2a. Context-aware follow-up: "Ab isko VS Code mein open karo" → use the
        #     folder JARVIS just created (last_folder) instead of a fresh search.
        if any(w in c for w in ["vs code", "vscode", "visual studio code"]) and any(w in c for w in ["open", "kholo", "khol", "chalao"]) and any(w in c for w in ["isko", "ise", "usko", "unko", "ye", "this", "is folder", "us folder", "wala folder"]):
            last_folder = self.memory.get_entity("last_folder")
            if last_folder:
                return {
                    "goal": f"open {Path(last_folder).name} folder in VS Code",
                    "action": "OPEN_FOLDER_IN_VSCODE",
                    "intent": "FILESYSTEM",
                    "target": Path(last_folder).name,
                    "environment": "LOCAL",
                    "step_plan": {
                        "step": step_num,
                        "tool": "open_folder_in_vscode",
                        "args": {"name": Path(last_folder).name, "path": last_folder},
                        "description": f"Open {Path(last_folder).name} folder in VS Code",
                    },
                }

        # 2b. VS Code Action & Python Script (code writing, NOT folder opening)
        if (any(w in c for w in ["vs code", "vscode", "visual studio code"]) and "folder" not in c) or ("python" in c and any(w in c for w in ["likho", "write", "create", "program", "code", "hello world"])):
            filename = "hello.py"
            file_match = re.search(r"(\w+\.py|\w+\.js|\w+\.txt)", c)
            if file_match:
                filename = file_match.group(1)
            code = 'print("Hello World")\n'
            run_flag = "run" in c
            return {
                "goal": f"open VS Code and create {filename}",
                "action": "OPEN_VSCODE",
                "intent": "CODE_TASK",
                "target": filename,
                "environment": "LOCAL",
                "step_plan": {
                    "step": step_num,
                    "tool": "open_vscode",
                    "args": {"filename": filename, "code": code, "run": run_flag},
                    "description": f"Open VS Code and write {filename}",
                }
            }

        # 3. Calling Action ("Call Raj", "Amit ko phone lagao", "Now call Raj")
        if any(kw in c for kw in ["call ", "call", "phone lagao", "call lagao", "call karo", "dial "]):
            contact_target = None
            m_pro_call = re.search(r"^(?:now\s+|ab\s+)?(usko|unko|use|ise|unhe|isko)\s+(?:call\s+karo|phone\s+lagao|call\s+lagao|call)", c)
            if m_pro_call:
                contact_target = m_pro_call.group(1).strip()
            if not contact_target:
                m_hi = re.search(r"(?:now\s+|ab\s+)?([a-zA-Z\u0900-\u097F\s]+?)\s+ko\s+(?:call\s+karo|phone\s+lagao|call\s+lagao|call)", c)
                if m_hi:
                    contact_target = m_hi.group(1).strip()
            if not contact_target:
                m_en = re.search(r"(?:now\s+)?(?:call|dial|phone)\s+(?:to\s+)?([a-zA-Z\u0900-\u097F\s]+)", c)
                if m_en:
                    contact_target = m_en.group(1).strip()

            if contact_target and contact_target.lower() not in ["open", "close", "start", "stop"]:
                res = contact_manager.resolve_contact(contact_target, context=context)
                if res.is_ambiguous:
                    return {
                        "is_ambiguous": True,
                        "ambiguity_prompt": res.ambiguity_prompt,
                        "matches": res.candidate_matches,
                        "action_type": "call",
                        "target": contact_target,
                        "environment": "BOTH",
                    }
                elif res.matched:
                    self.memory.set_resolved_contact({"id": res.contact_id, "name": res.name, "phone": res.phone, "email": res.email})
                    return {
                        "goal": f"call {res.name}",
                        "action": "CALL_CONTACT",
                        "intent": "CALL_CONTACT",
                        "target": res.name,
                        "environment": "BOTH",
                        "step_plan": {
                            "step": step_num,
                            "tool": "call_contact",
                            "args": {"contact_id": res.contact_id, "contact_name": res.name, "phone": res.phone},
                            "description": f"Call {res.name}",
                        }
                    }

        # 4. Natural Filesystem Actions ("Projects naam ka folder bana do", "Projects folder delete karo")
        #    Must run BEFORE message extraction so "Desktop par ... folder bana do" is not
        #    misread as "Desktop" being a contact/person.
        filesystem_request = self._handle_filesystem_request(oc, step_num)
        if filesystem_request:
            return filesystem_request

        # 5. Messaging Action ("Anshu ko Hi bhej do", "Send Amit a message saying ...", "usko hi bhejo")
        message_request = self._extract_generic_message(oc)
        if message_request:
            res = contact_manager.resolve_contact(message_request["contact"], context=context)
            if res.is_pronoun and not res.matched:
                return {
                    "is_ambiguous": True,
                    "ambiguity_prompt": "Aap kisko message bhejna chahte hain? Kripya naam bataiye.",
                    "matches": [],
                    "action_type": "message",
                    "target": message_request["contact"],
                    "environment": "BOTH",
                    "pending_message": message_request["message"],
                }
            selected_contact_name = message_request["contact"]
            selected_contact_id = None
            if res.matched and not res.is_ambiguous:
                selected_contact_name = res.name or message_request["contact"]
                selected_contact_id = res.contact_id
                self.memory.set_resolved_contact({"id": res.contact_id, "name": res.name, "phone": res.phone, "email": res.email})
            return {
                "goal": f"send message to {selected_contact_name}",
                "action": "SEND_MESSAGE",
                "intent": "MESSAGE_CONTACT",
                "target": selected_contact_name,
                "environment": "BOTH",
                "step_plan": {
                    "step": step_num,
                    "tool": "send_whatsapp",
                    "args": {
                        "contact_id": selected_contact_id,
                        "contact": selected_contact_name,
                        "message": message_request["message"],
                        "channel": message_request.get("channel", "whatsapp"),
                    },
                    "description": f"Send WhatsApp message to {selected_contact_name}",
                }
            }

        # 5. Bluetooth Control ("Bluetooth off karo", "Bluetooth on karo")
        if "bluetooth" in c:
            if any(kw in c for kw in ["status", "state", "stauts", "condition", "batao"]):
                return {
                    "goal": "check bluetooth status",
                    "action": "SYSTEM_ACTION",
                    "target": "Bluetooth",
                    "environment": "LOCAL",
                    "step_plan": {"step": step_num, "tool": "get_bluetooth_status", "args": {}, "description": "Check actual Windows Bluetooth state"}
                }
            if any(kw in c for kw in ["off", "disable", "band", "close", "stop"]):
                return {
                    "goal": "turn off bluetooth",
                    "action": "BLUETOOTH_OFF",
                    "target": "Bluetooth",
                    "environment": "LOCAL",
                    "step_plan": {"step": step_num, "tool": "disable_bluetooth", "args": {}, "description": "Disable Bluetooth on Windows"}
                }
            if any(kw in c for kw in ["on", "enable", "start", "activate"]):
                return {
                    "goal": "turn on bluetooth",
                    "action": "BLUETOOTH_ON",
                    "target": "Bluetooth",
                    "environment": "LOCAL",
                    "step_plan": {"step": step_num, "tool": "enable_bluetooth", "args": {}, "description": "Enable Bluetooth on Windows"}
                }

        # 6. Notepad writing
        writing_request = self._extract_writing_request(c)
        if writing_request and writing_request.get("topic"):
            return {
                "goal": f"draft {writing_request['topic']} in Notepad",
                "action": "OPEN_NOTEPAD",
                "target": "Notepad",
                "environment": "LOCAL",
                "step_plan": {
                    "step": step_num,
                    "tool": "open_notepad",
                    "args": {
                        "content": writing_request.get("content"),
                        "topic": writing_request["topic"],
                        "language": writing_request["language"],
                        "length": writing_request["length"],
                        "research_required": writing_request["research_required"],
                        "save_file": writing_request["save_required"],
                        "auto_save": True,
                    },
                    "description": f"Write {writing_request['topic']} in Notepad and save it"
                }
            }

        # 8. Chrome Website Search ("Google par latest AI news search karo")
        if ("google par" in c or "google pe" in c or "search google for" in c) and any(w in c for w in ["search", "dhoondo", "check"]):
            query = re.sub(r"^(.*?(?:google\s+(?:par|pe)|search\s+google\s+for)\s*)", "", c).strip()
            query = re.sub(r"\s+(?:search\s+karo|search\s+kar\s+do|dhoondo|check\s+karo)$", "", query).strip()
            if query:
                return {
                    "goal": f"search Google for {query}",
                    "action": "SEARCH_WEBSITE",
                    "target": query,
                    "environment": "ONLINE",
                    "browser": "Chrome",
                    "step_plan": {
                        "step": step_num,
                        "tool": "search_in_chrome",
                        "args": {"site": "google", "query": query},
                        "description": f"Search Google for {query}",
                    }
                }

        # 9. Website Opening ("StrangerTalk kholo", "GitHub kholo", "Chrome mein github.com kholo", "Canva kholo", "Spotify kholo")
        website_target = self._extract_website_target(c)
        if website_target:
            return {
                "goal": f"open {website_target} website in Chrome",
                "action": "OPEN_WEBSITE",
                "target": website_target,
                "environment": "ONLINE",
                "browser": "Chrome",
                "step_plan": {
                    "step": step_num,
                    "tool": "open_website",
                    "args": {"target": website_target},
                    "description": f"Open {website_target} in Chrome",
                }
            }

        # 10. Web Search & Research
        is_current_info = any(kw in c for kw in CURRENT_INFO_KEYWORDS)
        is_explicit_search = any(kw in c for kw in SEARCH_TRIGGER_KEYWORDS)
        if is_current_info or is_explicit_search:
            query = re.sub(
                r"^(jarvis\s+)?(search\s+(the\s+)?web\s+for|search\s+for|search|google\s+par\s+dekh\s+ke\s+batao|internet\s+par\s+check\s+karo|latest\s+information\s+search\s+karo|web\s+par\s+check\s+karke\s+batao|ke\s+baare\s+mein\s+batao|batao|kya\s+hua|about|tell\s+me\s+about|search\s+karo)\s*",
                "",
                c,
                flags=re.IGNORECASE
            ).strip()
            if "ke baare mein" in c:
                query = re.sub(r"\s+ke\s+baare\s+mein(\s+batao)?", "", c).strip()
            if not query or len(query) < 3:
                query = c

            return {
                "goal": f"search web for {query.strip()}",
                "action": "SEARCH_WEB",
                "target": query.strip(),
                "environment": "ONLINE",
                "step_plan": {
                    "step": step_num,
                    "tool": "search_web",
                    "args": {"query": query.strip(), "is_current_info": is_current_info},
                    "description": f"Search web for '{query.strip()}'",
                }
            }

        # 11. Run Code
        if c in ["run karo", "run it", "run the code", "execute it", "run code"]:
            last_file = self.memory.get_entity("last_file", "hello.py")
            return {
                "goal": f"execute {last_file}",
                "action": "RUN_CODE",
                "target": last_file,
                "environment": "LOCAL",
                "step_plan": {
                    "step": step_num,
                    "tool": "open_vscode",
                    "args": {"filename": last_file, "run": True},
                    "description": f"Execute {last_file}",
                }
            }

        # 12. Email Action
        if "email" in c or "mail" in c:
            to_match = re.search(r"([a-zA-Z\u0900-\u097F\s]+?)\s+ko|to\s+([a-zA-Z\u0900-\u097F\s]+)", c)
            to_target = (to_match.group(1) or to_match.group(2)).strip() if to_match else None
            if to_target:
                res = contact_manager.resolve_contact(to_target, context=context)
                if res.matched:
                    draft_only = not ("send" in c or "bhejo" in c or "send it" in c)
                    return {
                        "goal": f"send email to {res.name}",
                        "action": "SEND_EMAIL",
                        "target": res.name,
                        "environment": "BOTH",
                        "step_plan": {
                            "step": step_num,
                            "tool": "send_email",
                            "args": {"recipient_contact_id": res.contact_id, "to": res.name, "subject": "Follow-up", "body": f"Dear {res.name},\n\nBest regards,\n{self.user_name}", "draft_only": draft_only},
                            "description": f"Send email to {res.name}",
                        }
                    }

        # 13. Application Open Action ("Chrome kholo", "Open Calculator")
        if any(c.startswith(p) for p in ["open ", "launch ", "start ", "kholo "]) or any(c.endswith(s) for s in [" kholo", " open karo", " start karo"]):
            app_name = re.sub(r"^(open|launch|start|kholo)\s+(my\s+)?", "", c)
            app_name = re.sub(r"\s+(kholo|open karo|start karo)$", "", app_name).strip()
            tool_name = "open_chrome" if app_name.lower() == "chrome" else "open_application"
            return {
                "goal": f"open {app_name}",
                "action": "OPEN_APPLICATION",
                "target": app_name,
                "environment": "LOCAL",
                "step_plan": {
                    "step": step_num,
                    "tool": tool_name,
                    "args": {"name": app_name} if tool_name == "open_application" else {},
                    "description": f"Open {app_name}",
                }
            }

        # 14. Application Close Action
        if any(c.startswith(p) for p in ["close ", "quit ", "exit ", "band karo "]) or c.endswith(" band karo"):
            app_name = re.sub(r"^(close|quit|exit|band karo)\s+", "", c)
            app_name = re.sub(r"\s+band karo$", "", app_name).strip()
            return {
                "goal": f"close {app_name}",
                "action": "CLOSE_APPLICATION",
                "target": app_name,
                "environment": "LOCAL",
                "step_plan": {
                    "step": step_num,
                    "tool": "close_application",
                    "args": {"name": app_name},
                    "description": f"Close {app_name}",
                }
            }

        # 15. Screenshot / Lock
        if "screenshot" in c:
            return {
                "goal": "capture screen",
                "action": "SYSTEM_ACTION",
                "target": "Screen",
                "environment": "LOCAL",
                "step_plan": {"step": step_num, "tool": "screenshot", "args": {}, "description": "Capture screenshot"}
            }
        if "lock" in c and ("computer" in c or "screen" in c or "workstation" in c):
            return {
                "goal": "lock Windows workstation",
                "action": "SYSTEM_ACTION",
                "target": "Workstation",
                "environment": "LOCAL",
                "step_plan": {"step": step_num, "tool": "lock_workstation", "args": {}, "description": "Lock computer"}
            }

        return None
