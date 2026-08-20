import time
import logging
import threading
from typing import Dict, Any, Optional, Callable
from app.config import config
from app.agent.profile import profile_manager
from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.tools import tool_registry
from app.automation.executor import TaskExecutor
from app.automation.task_manager import task_manager
from app.voice.tts import tts_service, VoiceTTS
from app.voice.stt import stt_service, VoiceSTT

logger = logging.getLogger("JARVIS.Agent")


class JarvisAgent:
    """Master JARVIS Assistant Agent managing voice loop, reasoning, tools, and execution."""

    def __init__(self, on_status_change: Optional[Callable[[str, str], None]] = None):
        self.memory = JarvisMemory(conversation_timeout=config.conversation_timeout)
        self.brain = JarvisBrain(memory=self.memory)
        self.executor = TaskExecutor(memory=self.memory)
        self.tts = tts_service
        self.stt = stt_service
        self.on_status_change = on_status_change
        self.status = "IDLE"
        self._is_running = False

        # Log User Profile on startup
        logger.info(f"[USER_PROFILE] Loaded: {profile_manager.user_name} ({profile_manager.preferred_language})")

    def _set_status(self, status: str, detail: str = ""):
        self.status = status
        logger.info(f"Status changed -> {status} ({detail})")
        if self.on_status_change:
            try:
                self.on_status_change(status, detail)
            except Exception as e:
                logger.debug(f"Status callback notice: {e}")

    def process_command(self, user_text: str) -> Dict[str, Any]:
        """Processes a single command (from Voice STT or Text UI) through the complete pipeline."""
        start_ts = time.time()
        clean_input = user_text.strip()
        if not clean_input:
            return {"status": "empty"}

        logger.info(f"[STT] Transcript: {clean_input}")
        self.memory.record_interaction("user", clean_input)

        try:
            # 1. THINKING Phase
            self._set_status("THINKING", clean_input)
            decision_start = time.time()
            schemas = tool_registry.get_schemas()
            decision = self.brain.plan_and_reason(clean_input, schemas)
            logger.info(f"[PERF] LLM/intent decision: {round((time.time() - decision_start) * 1000, 1)} ms")

            if not decision:
                decision = {
                    "intent": "ERROR",
                    "speech_ack": "I didn't get a valid response from my AI service. Please try again."
                }

            intent = decision.get("intent", "COMMAND")
            logger.info(f"[INTENT] {intent}")

            # 2. STOP / SLEEP Intent
            if intent in ["STOP", "SLEEP"]:
                self.tts.stop_speaking()
                ack = decision.get("speech_ack", "Standing by.")
                self._set_status("SPEAKING", ack)
                self.tts.speak(ack)
                self._set_status("STANDBY" if intent == "SLEEP" else "LISTENING")
                return {"status": "stopped", "message": ack, "response": ack}

            # 3. VOICE_TEST Intent
            if intent == "VOICE_TEST":
                self._set_status("SPEAKING", "Testing voice...")
                diag = self.tts.test_voice()
                self._set_status("LISTENING")
                return {"status": "voice_test", "diagnostics": diag, "response": "Voice test complete."}

            # 4. Direct Speech / Knowledge / Personal Memory / Clarification Intents
            #    Only when the decision carries NO executable plan. A FILESYSTEM or
            #    CLARIFICATION intent WITH a plan (e.g. create_folder) must fall
            #    through to the tool executor below, otherwise the folder is never
            #    actually created/opened/deleted.
            if intent in ["CONVERSATION", "WAKE", "GENERAL_KNOWLEDGE", "CURRENT_INFORMATION", "PERSONAL_MEMORY", "ACTIVITY_MEMORY", "FILESYSTEM", "CLARIFICATION", "CONFIRMATION_REJECTED"] and not decision.get("plan"):
                ack = decision.get("speech_ack", "Yes, sir?")
                if not ack or not ack.strip():
                    ack = "I'm here."
                
                # Check search flag for debug log
                logger.info(f"[SEARCH] Required: False")
                
                self._set_status("SPEAKING", ack)
                self.tts.speak(ack)
                self.memory.record_interaction("assistant", ack)
                self._set_status("LISTENING")
                return {
                    "status": "awaiting_confirmation" if decision.get("requires_confirmation") else ("answered" if intent in ["PERSONAL_MEMORY", "ACTIVITY_MEMORY", "GENERAL_KNOWLEDGE", "CURRENT_INFORMATION", "FILESYSTEM"] else ("clarification" if intent == "CLARIFICATION" else ("conversation" if intent != "WAKE" else "no_plan"))),
                    "response": ack,
                    "spoken_summary": ack,
                    "intent": intent,
                    "requires_confirmation": bool(decision.get("requires_confirmation")),
                    "memory_events": decision.get("memory_events", []),
                }

            # 5. Tool Execution Intent
            plan = decision.get("plan", [])
            if not plan:
                ack = decision.get("speech_ack", "I understood, but no specific action was required.")
                self._set_status("SPEAKING", ack)
                self.tts.speak(ack)
                self.memory.record_interaction("assistant", ack)
                self._set_status("LISTENING")
                return {"status": "no_plan", "response": ack, "spoken_summary": ack}

            # Log search / contact details
            has_search = any(step.get("tool") == "search_web" for step in plan)
            logger.info(f"[SEARCH] Required: {has_search}")

            for step in plan:
                if step.get("tool") in ["call_contact", "send_whatsapp", "send_email"]:
                    cname = step.get("args", {}).get("contact_name") or step.get("args", {}).get("contact") or step.get("args", {}).get("to")
                    cid = step.get("args", {}).get("contact_id") or step.get("args", {}).get("recipient_contact_id")
                    logger.info(f"[CONTACT] Requested/Resolved: '{cname}' (ID: {cid})")

            # If search is in plan, announce interim search message first
            if has_search:
                interim = config.search_interim_message
                self._set_status("SEARCHING", interim)
                self.tts.speak(interim, block=True)

            # 6. EXECUTING Phase — run through the non-blocking TaskManager so
            #    a new command cancels the previous task and no plan can block
            #    the voice loop forever (per-tool timeouts + watchdog).
            self._set_status("EXECUTING", f"{len(plan)} step(s)")
            exec_start = time.time()
            exec_report = task_manager.run_plan(
                plan,
                self.executor.execute_plan,
                description=decision.get("goal", "execute plan"),
            )
            logger.info(f"[PERF] Tool execution: {round((time.time() - exec_start) * 1000, 1)} ms")
            spoken_response = exec_report.get("spoken_summary", "Done.")
            if not spoken_response or not spoken_response.strip():
                spoken_response = "Execution completed."
            exec_report.setdefault("status", "answered")
            exec_report.setdefault("response", spoken_response)

            # Have the LLM gateway craft the final natural sentence from the
            # tool result (TOOL RESULT -> OPENROUTER -> FINAL RESPONSE).
            # Falls back to the executor summary on any failure/absence.
            if exec_report.get("success"):
                llm_start = time.time()
                final = self.brain.generate_final_response(clean_input, decision, exec_report)
                if final and final.strip():
                    spoken_response = final.strip()
                    exec_report["spoken_summary"] = spoken_response
                    exec_report["response"] = spoken_response
                    logger.info(f"[PERF] LLM final response: {round((time.time() - llm_start) * 1000, 1)} ms")

            # Handle disambiguation — stay in listening, don't crash
            if exec_report.get("requires_disambiguation"):
                self._set_status("SPEAKING", spoken_response)
                self.tts.speak(spoken_response)
                self.memory.record_interaction("assistant", spoken_response)
                self._set_status("LISTENING")
                return exec_report

            # Handle recoverable send failure — ask retry, stay alive
            if not exec_report.get("success") and self.memory.get_pending_retry():
                self._set_status("SPEAKING", spoken_response)
                self.tts.speak(spoken_response)
                self.memory.record_interaction("assistant", spoken_response)
                self._set_status("LISTENING")
                return exec_report

            # 7. SPEAKING Phase
            self._set_status("SPEAKING", spoken_response)
            tts_start = time.time()
            self.tts.speak(spoken_response)
            logger.info(f"[PERF] TTS: {round((time.time() - tts_start) * 1000, 1)} ms")
            self.memory.record_interaction("assistant", spoken_response)

            # 8. Return to LISTENING
            self._set_status("LISTENING")
            logger.info(f"[PERF] Total pipeline: {round((time.time() - start_ts) * 1000, 1)} ms")
            return exec_report

        except Exception as e:
            logger.error(f"Global Pipeline Error: {e}", exc_info=True)
            error_msg = "Kuch gadbad ho gayi. Dobara try karein."
            self._set_status("ERROR", error_msg)
            try:
                self.tts.speak(error_msg)
            except Exception:
                pass
            self._set_status("LISTENING")
            return {"status": "error", "message": str(e), "response": error_msg}

    def start(self, run_voice: bool = True):
        """Starts the JARVIS assistant."""
        self._is_running = True
        logger.info("Starting JARVIS Assistant...")

        if config.speak_startup_message:
            self._set_status("SPEAKING", "Startup")
            self.tts.speak(config.startup_greeting)

        self._set_status("LISTENING", "Awaiting wake word or command")

        if run_voice:
            # Attach background listener callback
            self.stt.start_background_listening(self.process_command)

    def stop(self):
        """Stops the JARVIS assistant and cancels voice listening."""
        self._is_running = False
        self.stt.stop_background_listening()
        self.tts.stop_speaking()
        self._set_status("IDLE", "Stopped")
        logger.info("JARVIS Assistant stopped.")
