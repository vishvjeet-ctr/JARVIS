import os
import re
import time
import difflib
import logging
import subprocess
from typing import Dict, Any, List, Optional
from app.config import config
from app.tools.base import BaseTool, ToolResult
from app.agent.contacts import contact_manager
from app.agent.contact_selection import build_disambiguation_prompt
from app.automation.task_state import WhatsAppTaskManager, TaskState
from app.automation.whatsapp_ui import WhatsAppDesktopUI, CHAT_OPEN_TIMEOUT, find_whatsapp_search_results

logger = logging.getLogger("JARVIS.WhatsApp")
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

_task_manager = WhatsAppTaskManager(task_timeout=float(config.task_timeout))


def normalize_contact_name(name: str) -> Dict[str, Any]:
    raw = (name or "").strip().lower()
    clean = re.sub(r"[^a-z0-9\u0900-\u097F\s]", " ", raw)
    clean = re.sub(r"\s+", " ", clean).strip()
    tokens = [t for t in clean.split(" ") if t]

    removable_context_words = {
        "mr", "mrs", "ms", "dr", "sir", "madam", "ji",
        "bhai", "bhaiya", "didi", "uncle", "aunty",
        "bro", "brother", "sister",
    }
    core_tokens = [t for t in tokens if t not in removable_context_words]
    if not core_tokens:
        core_tokens = tokens[:]

    return {
        "raw": raw,
        "clean": clean,
        "tokens": tokens,
        "core_tokens": core_tokens,
    }


def score_contact_match(requested_name: str, candidate_name: str) -> Dict[str, Any]:
    req = normalize_contact_name(requested_name)
    cand = normalize_contact_name(candidate_name)

    req_clean = req["clean"]
    cand_clean = cand["clean"]
    req_tokens = req["core_tokens"]
    cand_tokens = cand["core_tokens"]
    req_token_set = set(req_tokens)
    cand_token_set = set(cand_tokens)
    matched_tokens = sorted(req_token_set.intersection(cand_token_set))

    if not req_clean or not cand_clean:
        return {
            "candidate": candidate_name,
            "score": 0.0,
            "matched_tokens": [],
            "match_type": "invalid",
        }

    if req_clean == cand_clean:
        return {
            "candidate": candidate_name,
            "score": 1.0,
            "matched_tokens": matched_tokens,
            "match_type": "exact_normalized_match",
        }

    req_cov = len(matched_tokens) / max(1, len(req_token_set))
    cand_cov = len(matched_tokens) / max(1, len(cand_token_set))
    jaccard = len(matched_tokens) / max(1, len(req_token_set.union(cand_token_set)))
    fuzzy = difflib.SequenceMatcher(None, req_clean, cand_clean).ratio()
    prefix_match = cand_clean.startswith(req_clean) or req_clean.startswith(cand_clean)
    substring_match = req_clean in cand_clean or cand_clean in req_clean

    score = (0.45 * req_cov) + (0.2 * cand_cov) + (0.2 * jaccard) + (0.15 * fuzzy)
    match_type = "fuzzy_match"

    if prefix_match and req_cov >= 0.5:
        score = max(score, 0.90)
        match_type = "prefix_match"
    elif substring_match and req_cov >= 0.5:
        score = max(score, 0.84)
        match_type = "substring_match"

    if len(matched_tokens) >= 2 and req_cov >= 0.66:
        score = max(score, 0.92)
        match_type = "partial_token_match"

    if len(matched_tokens) == 1 and len(req_token_set) > 1 and fuzzy < 0.70:
        score = min(score, 0.69)
        match_type = "weak_single_token_match"

    score = max(0.0, min(1.0, score))
    return {
        "candidate": candidate_name,
        "score": round(score, 4),
        "matched_tokens": matched_tokens,
        "match_type": match_type,
    }


def score_contact_matches(requested_name: str, results: List[str]) -> List[Dict[str, Any]]:
    deduped: List[str] = []
    seen = set()
    for r in results:
        n = (r or "").strip()
        if not n:
            continue
        key = n.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(n)

    scored = [score_contact_match(requested_name, candidate) for candidate in deduped]
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


class ResolveContactTool(BaseTool):
    name = "resolve_contact"
    description = "Resolves a user-specified contact by name using the contact directory without reusing a stale previous contact."
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "Contact name to resolve"}},
        "required": ["name"],
    }

    def execute(self, name: str) -> ToolResult:
        res = contact_manager.resolve_contact(name)
        if res.matched:
            return ToolResult(
                success=True,
                message=f"Resolved contact: {res.name}.",
                data={"contact": {"id": res.contact_id, "name": res.name, "phone": res.phone, "email": res.email}, "confidence": res.confidence},
                verified=True,
            )
        if res.is_ambiguous:
            return ToolResult(
                success=False,
                message=res.ambiguity_prompt or f"Multiple contacts found for '{name}'.",
                data={"contacts": res.candidate_matches},
                error="AmbiguousContact",
                verified=False,
            )
        return ToolResult(success=False, message=f"No contact found for '{name}'.", data={"query": name}, error="ContactNotFound")


class SearchContactTool(BaseTool):
    name = "search_contact"
    description = "Searches the user address book and contacts for phone numbers and contact details."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Name or keyword of contact to search (e.g. 'Amit', 'Raj')",
            }
        },
        "required": ["query"],
    }

    def execute(self, query: str) -> ToolResult:
        res = contact_manager.resolve_contact(query)
        if res.matched:
            return ToolResult(
                success=True,
                message=f"Found contact: {res.name} ({res.phone}).",
                data={"contacts": [{"name": res.name, "phone": res.phone, "id": res.contact_id}]},
                verified=True,
            )
        if res.is_ambiguous:
            names = ", ".join(c["name"] for c in res.candidate_matches)
            return ToolResult(
                success=False,
                message=res.ambiguity_prompt or f"Multiple contacts found: {names}.",
                error="AmbiguousContact",
                data={"contacts": res.candidate_matches},
                verified=False,
            )
        return ToolResult(
            success=False,
            message=f"No contacts found matching '{query}'.",
            data={"contacts": []},
        )


class WhatsAppTool(BaseTool):
    name = "send_whatsapp"
    description = "Sends a WhatsApp message by opening WhatsApp, searching recipient, fuzzy-matching results, opening chat, sending, and verifying."
    parameters = {
        "type": "object",
        "properties": {
            "contact_id": {
                "type": "string",
                "description": "Unique ID of resolved contact (preferred when available).",
            },
            "contact": {
                "type": "string",
                "description": "Recipient name requested by user.",
            },
            "message": {
                "type": "string",
                "description": "The message body to send.",
            },
            "search_results": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional visible WhatsApp search results to score locally.",
            },
            "selected_contact": {
                "type": "string",
                "description": "Pre-resolved contact name when user already chose from candidates.",
            },
            "skip_search": {
                "type": "boolean",
                "description": "Skip contact search when contact is already resolved (retry flow).",
            },
        },
        "required": ["message"],
    }

    def __init__(self):
        self.auto_match_threshold = float(os.getenv("CONTACT_AUTO_MATCH_THRESHOLD", "0.90"))
        self.confirm_threshold = float(os.getenv("CONTACT_CONFIRM_THRESHOLD", "0.70"))
        self.search_timeout = float(config.whatsapp_search_timeout)
        self.send_timeout = float(config.whatsapp_send_timeout)
        self.chat_open_timeout = float(os.getenv("WHATSAPP_CHAT_OPEN_TIMEOUT", "10"))
        self.task_manager = _task_manager
        self._ui = WhatsAppDesktopUI()

    def _open_whatsapp(self) -> ToolResult:
        try:
            if hasattr(os, "startfile"):
                os.startfile("whatsapp:")
            else:
                subprocess.Popen(["cmd", "/c", "start", "", "whatsapp:"], shell=False)
        except Exception as e:
            logger.warning(f"Failed to launch WhatsApp URI: {e}")
            return ToolResult(success=False, message="WhatsApp open nahi ho paaya.", error="WhatsAppLaunchFailed", verified=False)

        # Wait for the actual UI Automation content window instead of a fixed
        # sleep or a process-name check. WhatsApp Desktop currently hosts the
        # usable interface in a Chromium child process.
        deadline = time.time() + min(self.search_timeout, 8.0)
        while time.time() < deadline:
            if self._ui.connect():
                if DEBUG:
                    print("[WHATSAPP] Opened")
                return ToolResult(success=True, message="WhatsApp opened.", verified=True, data={"launch_verified": True})
            time.sleep(0.25)
        return ToolResult(
            success=False,
            message="WhatsApp khula, lekin use ready hone mein problem aa rahi hai.",
            error="WhatsAppLaunchFailed",
            verified=False,
        )

    def _require_pyautogui(self):
        try:
            import pyautogui
            return pyautogui
        except Exception:
            return None

    def _search_whatsapp_contact(self, query: str) -> ToolResult:
        """Focus search box and type query; results collected separately."""
        if not self._ui.connect():
            pyautogui = self._require_pyautogui()
            if not pyautogui:
                return ToolResult(
                    success=False,
                    message="WhatsApp search automation ke liye pyautogui available nahi hai.",
                    error="AutomationUnavailable",
                )
        if not self._ui.focus_search_box():
            return ToolResult(success=False, message="Search box focus nahi ho paaya.", error="SearchFailed", verified=False)
        if DEBUG:
            print("[WHATSAPP] Search box focused")
        if not self._ui.clear_and_type_search(query):
            return ToolResult(success=False, message="WhatsApp search type nahi ho paaya.", error="SearchFailed", verified=False)
        return ToolResult(success=True, message=f"Searched WhatsApp for {query}.", verified=True)

    def _open_whatsapp_chat(self, contact_name: str) -> ToolResult:
        return self._open_whatsapp_chat_impl(contact_name, skip_search=False)

    def _open_whatsapp_chat_impl(self, contact_name: str, skip_search: bool = False) -> ToolResult:
        """Click the search result and verify chat opened."""
        # Retry never restarts an already-open chat. This also allows a send
        # retry to perform duplicate detection before typing a second message.
        if skip_search and self._ui.wait_for_chat_open(contact_name, timeout=0.5):
            return ToolResult(success=True, message=f"Opened chat: {contact_name}.", verified=True)

        if skip_search:
            if not self._ui.focus_search_box() or not self._ui.clear_and_type_search(contact_name):
                return ToolResult(
                    success=False,
                    message=f"{contact_name} ka chat open nahi ho paaya. Kya main dobara try karun?",
                    error="OpenChatFailed",
                    verified=False,
                )
            self._ui.wait_for_search_results(contact_name, timeout=self.search_timeout)

        if DEBUG:
            print(f"[WHATSAPP] Clicking candidate")
        clicked = self._ui.click_search_result(contact_name)
        if not clicked:
            return ToolResult(
                success=False,
                message=f"{contact_name} ka chat open nahi ho paaya. Kya main dobara try karun?",
                error="OpenChatFailed",
                verified=False,
            )
        if DEBUG:
            print("[WHATSAPP] Click completed")
            print("[WHATSAPP] Waiting for chat")

        if not self._ui.wait_for_chat_open(contact_name, timeout=self.chat_open_timeout):
            # Retry exactly the same, already-confirmed candidate once. Do not
            # substitute another chat or assume a composer means success.
            if self._ui.click_search_result(contact_name) and self._ui.wait_for_chat_open(
                contact_name, timeout=self.chat_open_timeout
            ):
                return ToolResult(success=True, message=f"Opened chat: {contact_name}.", verified=True)
            return ToolResult(
                success=False,
                message=f"{contact_name} ka chat open nahi ho paaya. Kya main dobara try karun?",
                error="OpenChatFailed",
                verified=False,
            )
        return ToolResult(success=True, message=f"Opened chat: {contact_name}.", verified=True)

    def _collect_candidate_names(self, requested_name: str, injected_results: Optional[List[str]]) -> List[str]:
        if injected_results:
            return [str(x).strip() for x in injected_results if str(x).strip()]

        # Read actual visible WhatsApp search results from UI
        ui_candidates = find_whatsapp_search_results(requested_name, self._ui)
        if ui_candidates:
            if DEBUG:
                print(f"[WHATSAPP] Search results loaded: {ui_candidates[:5]}")
            return ui_candidates

        # Never invent a UI candidate from the address book. A contact may be
        # valid locally but absent from WhatsApp; clicking a random first row is
        # more dangerous than reporting no match.
        return []

    def _select_best_contact(self, requested_name: str, candidates: List[str]) -> Dict[str, Any]:
        scored = score_contact_matches(requested_name, candidates)
        if not scored:
            return {"status": "not_found", "scored": []}

        top = scored[0]
        second_score = scored[1]["score"] if len(scored) > 1 else 0.0
        lead_gap = top["score"] - second_score
        close_matches = [s for s in scored if (top["score"] - s["score"]) <= 0.06 and s["score"] >= self.confirm_threshold]

        if top["score"] >= self.auto_match_threshold and lead_gap >= 0.08 and len(close_matches) == 1:
            return {"status": "selected", "selected": top, "scored": scored}

        if top["score"] >= self.confirm_threshold:
            return {"status": "ambiguous", "selected": top, "scored": scored, "close_matches": close_matches}

        return {"status": "not_found", "selected": top, "scored": scored}

    def _type_and_send_whatsapp_message(self, message: str) -> ToolResult:
        if not self._ui.focus_message_composer():
            return ToolResult(success=False, message="Message composer focus nahi ho paaya.", error="ComposerNotFound", verified=False)
        if DEBUG:
            print("[WHATSAPP] Composer focused")
        if not self._ui.type_message(message):
            return ToolResult(success=False, message="Message type nahi ho paaya.", error="TypeFailed", verified=False)
        if DEBUG:
            print(f"[WHATSAPP] Message typed = {message}")
        if not self._ui.send_message():
            return ToolResult(success=False, message="Message send nahi ho paaya.", error="SendFailed", verified=False)
        if DEBUG:
            print("[WHATSAPP] Send triggered")
        return ToolResult(success=True, message="Message typed and sent.", verified=True)

    def _verify_message_send(self, message: str, typed_result: ToolResult, contact_name: str = "") -> ToolResult:
        if not typed_result.success:
            return ToolResult(success=False, message="Message send verify nahi ho paaya.", error="VerifyFailed", verified=False)
        if self._ui.message_already_sent(message):
            if DEBUG:
                print("[WHATSAPP] TASK SUCCESS (duplicate check)")
            return ToolResult(success=True, message="Message verified.", verified=True)
        if self._ui.verify_message_in_chat(message, timeout=self.send_timeout):
            if DEBUG:
                print("[WHATSAPP] TASK SUCCESS")
            return ToolResult(success=True, message="Message verified.", verified=True)
        return ToolResult(success=False, message="Message send verify nahi ho paaya.", error="VerifyFailed", verified=False)

    def _web_send_whatsapp(self, requested_name: str, message: str, debug_mode: bool = False) -> ToolResult:
        """Use Playwright to control WhatsApp Web and perform a verified send.
        Requires Playwright and a logged-in WhatsApp web session. The PLAYWRIGHT_USER_DATA_DIR
        environment variable can be set to reuse a persistent browser profile (recommended).
        """
        try:
            from pathlib import Path
            from playwright.sync_api import sync_playwright
        except Exception as e:
            logger.debug(f"Playwright not available: {e}")
            return ToolResult(success=False, message="Web automation unavailable (playwright not installed).", error="AutomationUnavailable")

        user_dir = os.getenv("PLAYWRIGHT_USER_DATA_DIR")
        if not user_dir:
            user_dir = str(Path.home() / "AppData" / "Local" / "WhatsAppWebProfile")

        context = None
        try:
            with sync_playwright() as p:
                # Launch persistent context so login can be reused
                context = p.chromium.launch_persistent_context(user_data_dir=user_dir, headless=False)
                # Prefer existing open page or create new one
                page = None
                try:
                    pages = context.pages
                    page = pages[0] if pages else context.new_page()
                except Exception:
                    page = context.new_page()

                page.goto("https://web.whatsapp.com", timeout=60000)

                # Quick non-blocking check for QR (login required)
                try:
                    qr = page.query_selector('canvas[aria-label="Scan me!"]')
                    if qr:
                        return ToolResult(success=False, message="WhatsApp Web not logged in. Please log in (scan QR).", error="NotLoggedIn")
                except Exception:
                    # ignore selector errors
                    pass

                # Try to focus search input (best-effort sequence)
                try:
                    # Try several selectors without long waits
                    selectors = [
                        'div[contenteditable="true"][data-tab="3"]',
                        'div[title="Search input textbox"]',
                        'input[placeholder^="Search"]',
                    ]
                    found = False
                    for sel in selectors:
                        try:
                            el = page.query_selector(sel)
                            if el:
                                el.click()
                                found = True
                                break
                        except Exception:
                            continue

                    if not found:
                        # attempt a keyboard-driven focus
                        page.keyboard.press('Control+F')
                        time.sleep(0.3)

                    page.keyboard.type(requested_name, delay=50)
                    page.wait_for_timeout(700)
                except Exception as e:
                    logger.debug(f"Search typing warning: {e}")

                # Open the first result (enter)
                try:
                    page.keyboard.press('Enter')
                    page.wait_for_timeout(700)
                except Exception:
                    pass

                # Focus composer
                try:
                    composer = page.query_selector('footer div[contenteditable="true"]')
                    if composer:
                        try:
                            composer.click()
                            page.keyboard.type(message, delay=50)
                            page.keyboard.press('Enter')
                            page.wait_for_timeout(900)
                        except Exception as e:
                            logger.warning(f"Playwright typing error on composer: {e}")
                    else:
                        # Fallback: try to focus any contentEditable element via JS and type into it
                        try:
                            # Try a recursive search that traverses shadow roots to find any contentEditable element
                            js = '''() => {
                                function findEditable(root) {
                                    try {
                                        if (root && root.isContentEditable) { root.focus(); return true; }
                                    } catch (e) {}
                                    if (root && root.shadowRoot) {
                                        try { if (findEditable(root.shadowRoot)) return true; } catch (e) {}
                                    }
                                    let children = root.children || [];
                                    for (let i = 0; i < children.length; i++) {
                                        try { if (findEditable(children[i])) return true; } catch (e) {}
                                    }
                                    return false;
                                }
                                return findEditable(document);
                            }'''
                            try:
                                focused = page.evaluate(js)
                                if focused:
                                    page.keyboard.type(message, delay=50)
                                    page.keyboard.press('Enter')
                                    page.wait_for_timeout(900)
                                else:
                                    return ToolResult(success=False, message="Message composer not found on WhatsApp Web.", error="ComposerNotFound")
                            except Exception as e:
                                logger.warning(f"Fallback composer focus error: {e}")
                                return ToolResult(success=False, message="Message composer not found on WhatsApp Web.", error="ComposerNotFound")
                        except Exception as e:
                            logger.warning(f"Fallback composer outer error: {e}")
                            return ToolResult(success=False, message="Message composer not found on WhatsApp Web.", error="ComposerNotFound")

                    # Verify send by checking last outgoing bubble text (best-effort)
                    try:
                        last_msgs = page.query_selector_all('div.message-out')
                        sent_ok = False
                        if last_msgs:
                            last_text = last_msgs[-1].inner_text().strip()
                            if message.strip() in last_text:
                                sent_ok = True
                        if sent_ok:
                            return ToolResult(success=True, message=f"Ho gaya, {requested_name} ko {message} bhej diya.", verified=True, data={"contact": requested_name})
                        return ToolResult(success=False, message="Message sent but verification failed on WhatsApp Web.", error="VerifyFailed", verified=False)
                    except Exception as e:
                        logger.warning(f"Playwright verification error: {e}")
                        return ToolResult(success=False, message="WhatsApp Web send failed.", error="SendFailed")
                except Exception as e:
                    logger.warning(f"Playwright send error: {e}")
                    return ToolResult(success=False, message="WhatsApp Web send failed.", error="SendFailed")
        except Exception as e:
            logger.warning(f"Playwright execution failed: {e}")
            return ToolResult(success=False, message="Web automation failed to start.", error="AutomationError")
        finally:
            try:
                if context:
                    context.close()
            except Exception:
                pass


    def execute(
        self,
        message: str,
        contact_id: Optional[str] = None,
        contact: Optional[str] = None,
        channel: Optional[str] = None,
        search_results: Optional[List[str]] = None,
        debug_mode: bool = False,
        selected_contact: Optional[str] = None,
        skip_search: bool = False,
    ) -> ToolResult:
        try:
            return self._execute_whatsapp_send(
                message=message,
                contact_id=contact_id,
                contact=contact,
                channel=channel,
                search_results=search_results,
                debug_mode=debug_mode,
                selected_contact=selected_contact,
                skip_search=skip_search,
            )
        except Exception as e:
            logger.error(f"[ERROR] WhatsApp send unhandled: {e}", exc_info=True)
            self.task_manager.mark_failed(str(e))
            return ToolResult(
                success=False,
                message="Message send nahi ho paaya. Kya main dobara try karun?",
                error="SendFailed",
                data={"recoverable": True},
                verified=False,
            )

    def _execute_whatsapp_send(
        self,
        message: str,
        contact_id: Optional[str] = None,
        contact: Optional[str] = None,
        channel: Optional[str] = None,
        search_results: Optional[List[str]] = None,
        debug_mode: bool = False,
        selected_contact: Optional[str] = None,
        skip_search: bool = False,
    ) -> ToolResult:
        msg = (message or "").strip()
        if not msg:
            return ToolResult(success=False, message="Message empty hai.", error="MissingMessage", verified=False)

        if not contact_id and not contact and not selected_contact:
            return ToolResult(
                success=False,
                message="Kripya contact ka naam batayein jisko message bhejna hai.",
                error="MissingContact",
                verified=False,
            )

        requested_name = (contact or "").strip()
        resolved_record = contact_manager.get_contact_by_id(contact_id) if contact_id else None
        if resolved_record and not requested_name:
            requested_name = resolved_record.name

        if selected_contact:
            requested_name = selected_contact

        if not requested_name:
            return ToolResult(success=False, message="Recipient name resolve nahi ho paaya.", error="RecipientMissing", verified=False)

        scored: List[Dict[str, Any]] = []
        selection: Dict[str, Any] = {}

        if DEBUG:
            print(f"[INTENT] SEND_MESSAGE")
            print(f"[RECIPIENT] {requested_name}")
            print(f"[MESSAGE] {msg}")
            print(f"[CHANNEL] WhatsApp")

        # Start or resume task context
        if not skip_search and not selected_contact:
            self.task_manager.start_task(requested_name, msg)

        self.task_manager.set_state(TaskState.OPENING_WHATSAPP)
        open_res = self._open_whatsapp()
        if not open_res.success:
            self.task_manager.mark_failed(open_res.error or "launch_failed")
            return open_res

        selected_name = selected_contact

        if not skip_search and not selected_name:
            self.task_manager.set_state(TaskState.SEARCHING_CONTACT)
            if DEBUG:
                print(f"[SEARCH] {requested_name}")
            # Search using the core name (relationship words like 'bhaiya'/'ji'
            # stripped) so WhatsApp finds the contact, while the full requested
            # name is kept for display and scoring.
            norm = normalize_contact_name(requested_name)
            search_query = " ".join(norm["core_tokens"]) if norm.get("core_tokens") else requested_name
            search_res = self._search_whatsapp_contact(search_query)
            if not search_res.success:
                self.task_manager.mark_failed(search_res.error or "search_failed")
                return search_res

            candidates = self._collect_candidate_names(requested_name, search_results)
            if DEBUG:
                print(f"[RESULTS] {candidates[:5]}")
            selection = self._select_best_contact(requested_name, candidates)
            scored = selection.get("scored", [])

            if DEBUG:
                top = scored[0] if scored else {}
                print(f"[CANDIDATES] {len(scored)}")
                if top:
                    print(f"[SELECTED] {top.get('candidate')} (score={top.get('score')}, match={top.get('match_type')})")

            if selection["status"] == "not_found":
                self.task_manager.mark_failed("ContactNotFound")
                data = {"requested_name": requested_name, "recoverable": False}
                if debug_mode:
                    data["scored_candidates"] = scored[:5]
                return ToolResult(
                    success=False,
                    message=f"WhatsApp mein '{requested_name}' ka reliable match nahi mila. Kripya aur clear naam boliye.",
                    error="ContactNotFound",
                    data=data,
                    verified=False,
                )

            if selection["status"] == "ambiguous":
                close_matches = selection.get("close_matches") or scored[:5]
                names = [x["candidate"] for x in close_matches]
                ambiguity_prompt = build_disambiguation_prompt(requested_name, names)
                self.task_manager.set_candidates(close_matches)
                if DEBUG:
                    print(f"[SELECTION] WAITING_FOR_USER ({len(names)} close candidates: {names})")
                data = {
                    "matches": close_matches,
                    "pending_message": msg,
                    "contact_query": requested_name,
                    "recipient_requested": requested_name,
                    "message": msg,
                    "channel": channel or "whatsapp",
                    "intent": "SEND_MESSAGE",
                }
                return ToolResult(
                    success=False,
                    message=ambiguity_prompt,
                    error="AmbiguousContact",
                    data=data,
                    verified=False,
                )

            selected = selection["selected"]
            selected_name = selected["candidate"]
            if DEBUG:
                print(f"[SELECTED] Auto-selected: {selected_name}")

        if not selected_name:
            return ToolResult(success=False, message="Contact select nahi ho paaya.", error="RecipientMissing", verified=False)

        if DEBUG:
            print(f"[CHAT] Opening: {selected_name}")
        self.task_manager.set_state(TaskState.OPENING_CHAT)
        open_chat_res = self._open_whatsapp_chat_impl(selected_name, skip_search=skip_search)
        if not open_chat_res.success:
            self.task_manager.mark_waiting_retry()
            return ToolResult(
                success=False,
                message=open_chat_res.message,
                error="OpenChatFailed",
                data={
                    "recoverable": True,
                    "contact": selected_name,
                    "message": msg,
                    "contact_id": contact_id,
                    "selected_contact": selected_name,
                    "skip_search": True,
                },
                verified=False,
            )
        if DEBUG:
            print(f"[CHAT] verified — {selected_name}")

        self.task_manager.set_state(TaskState.SENDING_MESSAGE)

        # Check for an already-sent message only during a retry. Performing
        # this check on a fresh command could mistake an old conversation
        # bubble for the new requested message.
        if skip_search and self._ui.message_already_sent(msg):
            self.task_manager.mark_completed()
            self.task_manager.clear()
            if DEBUG:
                print(f"[SEND] Already sent (duplicate protection): {msg}")
            return ToolResult(
                success=True,
                message=f"Ho gaya, {selected_name} ko {msg} pehle se bhej diya tha.",
                data={"contact": selected_name, "message": msg, "status": "already_sent"},
                verified=True,
            )

        if DEBUG:
            print(f"[COMPOSER] Focusing")
        send_res = self._type_and_send_whatsapp_message(msg)
        if DEBUG:
            if send_res.success:
                print(f"[MESSAGE_TYPED] {msg}")
                print(f"[SEND] triggered")
            else:
                print(f"[SEND] failed — {send_res.error}")
        if not send_res.success:
            self.task_manager.mark_waiting_retry()
            return ToolResult(
                success=False,
                message="Message send nahi ho paaya. Kya main dobara try karun?",
                error="SendFailed",
                data={
                    "recoverable": True,
                    "contact": selected_name,
                    "message": msg,
                    "contact_id": contact_id,
                    "selected_contact": selected_name,
                    "skip_search": True,
                },
                verified=False,
            )

        self.task_manager.set_state(TaskState.VERIFYING_MESSAGE)
        if DEBUG:
            print(f"[VERIFY] Checking outgoing message: {msg}")
        verify_res = self._verify_message_send(msg, send_res, selected_name)
        if not verify_res.success:
            self.task_manager.mark_waiting_retry()
            if DEBUG:
                print(f"[VERIFY] failed — message not found in chat")
            return ToolResult(
                success=False,
                message="Message send nahi ho paaya. Kya main dobara try karun?",
                error="VerifyFailed",
                data={
                    "recoverable": True,
                    "contact": selected_name,
                    "message": msg,
                    "contact_id": contact_id,
                    "selected_contact": selected_name,
                    "skip_search": True,
                },
                verified=False,
            )

        self.task_manager.mark_completed()
        final_spoken = f"Ho gaya, {selected_name} ko {msg} bhej diya."
        if DEBUG:
            print("[VERIFY] success")
            print(f"[TTS] {final_spoken}")


        chosen_contact_id = contact_id
        chosen_phone = ""
        for c in contact_manager.contacts:
            if c.name.lower() == selected_name.lower():
                chosen_contact_id = c.id
                chosen_phone = c.phone
                break

        out_data = {
            "contact_id": chosen_contact_id,
            "contact": selected_name,
            "message": msg,
            "status": "sent",
            "phone": chosen_phone,
            "match": selection.get("selected", {}) if selection else {},
            "search_performed": not skip_search,
        }
        if debug_mode:
            out_data["scored_candidates"] = scored[:5] if not skip_search else []

        self.task_manager.clear()
        return ToolResult(
            success=True,
            message=final_spoken,
            data=out_data,
            verified=True,
        )


class SendWhatsAppTool(WhatsAppTool):
    """Explicit alias for send_whatsapp."""
    name = "send_whatsapp"
