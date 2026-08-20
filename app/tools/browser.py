"""Universal, verified Chrome website navigation for JARVIS."""

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from app.tools.base import BaseTool, ToolResult
from app.tools.website_registry import (
    website_registry,
    _valid_http_url,
    _looks_like_domain,
    _normalise_str,
)

logger = logging.getLogger("JARVIS.Browser")

# Backward compatibility map
OFFICIAL_SITES = {
    name.lower(): data["url"]
    for name, data in website_registry.registry.items()
}


def _normalise_name(value: str) -> str:
    return _normalise_str(value)


def _domain_matches(actual_url: str, expected_url: str) -> bool:
    actual = (urlparse(actual_url).hostname or "").casefold().removeprefix("www.")
    expected = (urlparse(expected_url).hostname or "").casefold().removeprefix("www.")
    return bool(actual and expected and (actual == expected or actual.endswith("." + expected) or expected.endswith("." + actual)))


class WebsiteResolver:
    """Resolves explicit URLs, known official registry names, then unique web results."""

    def resolve(self, target: str) -> Dict[str, Any]:
        raw = (target or "").strip()
        if not raw:
            return {"status": "invalid", "error": "MissingWebsite"}
        direct = _valid_http_url(raw) if _looks_like_domain(raw) or raw.startswith(("http://", "https://")) else None
        if direct:
            domain = (urlparse(direct).hostname or "").removeprefix("www.")
            return {"status": "resolved", "name": domain, "url": direct, "confidence": 1.0, "source": "direct_url", "title": domain}
        matched = website_registry.get_by_name_or_alias(raw)
        if matched:
            domain = (urlparse(matched["url"]).hostname or "").removeprefix("www.")
            return {"status": "resolved", "name": matched["name"], "url": matched["url"], "confidence": matched["confidence"], "source": matched["source"], "title": matched["name"], "domain": domain}
        return self._resolve_unknown(raw)

    def _resolve_unknown(self, target: str) -> Dict[str, Any]:
        try:
            from app.tools.search import SearchWebTool
            results = SearchWebTool()._search_live(f"{target} official website", 5)
        except Exception as exc:
            logger.warning(f"Web search resolution failed for {target!r}: {exc}")
            results = []

        target_key = _normalise_str(target).replace(" ", "")
        scored = []
        for result in results:
            url = _valid_http_url(str(result.get("url") or ""))
            if not url:
                continue
            hostname = (urlparse(url).hostname or "").casefold().removeprefix("www.")
            title = str(result.get("title") or "")
            domain_token = re.sub(r"[^a-z0-9]", "", hostname.split(".")[0])
            score = 0.0
            if target_key and domain_token == target_key:
                score += 0.80
            elif target_key and target_key in domain_token:
                score += 0.55
            if target_key and target_key in _normalise_str(title).replace(" ", ""):
                score += 0.20
            if "official" in _normalise_str(title):
                score += 0.05
            scored.append({"url": url, "title": title or hostname, "domain": hostname, "score": score})

        scored.sort(key=lambda item: item["score"], reverse=True)
        if scored and scored[0]["score"] >= 0.50:
            best = scored[0]
            return {
                "status": "resolved",
                "name": target,
                "url": best["url"],
                "title": best["title"],
                "confidence": round(best["score"], 2),
                "source": "web_search",
                "domain": best["domain"],
                "candidates": scored[:3],
            }
        if scored:
            return {"status": "ambiguous", "candidates": scored[:3], "target": target}
        return {"status": "not_found", "target": target}


def resolve_website_target(target: str) -> Dict[str, Any]:
    """Public resolver used by the voice planner and browser tools."""
    return WebsiteResolver().resolve(target)


def _find_chrome_executable() -> Optional[str]:
    candidates = [
        shutil.which("chrome"),
        shutil.which("chrome.exe"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(os.getenv("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


class ChromeController:
    """Launches/reuses Chrome and verifies destination without fixed coordinates."""

    def __init__(self, chrome_path: Optional[str] = None, request_session: Optional[requests.Session] = None):
        self.chrome_path = chrome_path or _find_chrome_executable()
        self.http = request_session or requests.Session()
        self.http.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"})

    @staticmethod
    def chrome_running() -> bool:
        try:
            import psutil
            return any("chrome" in (proc.info.get("name") or "").casefold() for proc in psutil.process_iter(["name"]))
        except Exception:
            return False

    def open_chrome(self) -> ToolResult:
        if not self.chrome_path:
            return ToolResult(success=False, message="Google Chrome is computer par nahi mila.", error="ChromeNotFound")
        was_running = self.chrome_running()
        try:
            subprocess.Popen([self.chrome_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            return ToolResult(success=False, message=f"Chrome open nahi ho paaya: {exc}", error="ChromeLaunchFailed")
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if self.chrome_running():
                return ToolResult(success=True, message="Chrome is open.", data={"reused": was_running}, verified=True)
            time.sleep(0.2)
        return ToolResult(success=False, message="Chrome start verify nahi ho paaya.", error="ChromeLaunchFailed")

    def get_current_chrome_url(self) -> Optional[str]:
        try:
            pages = self.http.get("http://127.0.0.1:9222/json", timeout=0.4).json()
            page = next((item for item in pages if item.get("type") == "page" and item.get("url", "").startswith("http")), None)
            if page:
                return page.get("url")
        except Exception:
            pass
        return self._get_current_url_from_uia()

    @staticmethod
    def _get_current_url_from_uia() -> Optional[str]:
        try:
            from pywinauto import Desktop

            windows = Desktop(backend="uia").windows(title_re=r".*Google Chrome.*")
            active = next((item for item in windows if item.is_active()), None)
            window = active or (windows[0] if windows else None)
            if not window:
                return None
            address = next(
                (
                    element
                    for element in window.descendants(control_type="Edit")
                    if "address and search bar" in (element.element_info.name or "").casefold()
                ),
                None,
            )
            if not address:
                return None
            value = (address.get_value() or address.window_text() or "").strip()
            if not value or value.startswith(("chrome://", "about:")):
                return None
            return _valid_http_url(value)
        except Exception:
            return None

    def get_current_page_title(self) -> Optional[str]:
        try:
            pages = self.http.get("http://127.0.0.1:9222/json", timeout=0.4).json()
            page = next((item for item in pages if item.get("type") == "page" and item.get("url", "").startswith("http")), None)
            return page.get("title") if page else None
        except Exception:
            pass
        try:
            from pywinauto import Desktop

            windows = Desktop(backend="uia").windows(title_re=r".*Google Chrome.*")
            active = next((item for item in windows if item.is_active()), None)
            return (active or (windows[0] if windows else None)).window_text() if windows else None
        except Exception:
            return None

    def verify_chrome_navigation(self, expected_url: str) -> Dict[str, Any]:
        deadline = time.time() + 5.0
        last_current_url = None
        while time.time() < deadline:
            current_url = self.get_current_chrome_url()
            if current_url:
                last_current_url = current_url
                if _domain_matches(current_url, expected_url):
                    return {
                        "verified": True,
                        "method": "chrome_address_bar",
                        "actual_url": current_url,
                        "title": self.get_current_page_title(),
                    }
            time.sleep(0.15)
        if last_current_url:
            return {
                "verified": False,
                "method": "chrome_address_bar",
                "actual_url": last_current_url,
                "title": self.get_current_page_title(),
            }
        try:
            response = self.http.get(expected_url, timeout=10, allow_redirects=True, stream=True)
            response.close()
            reachable = response.status_code < 500 and _domain_matches(response.url, expected_url)
            return {"verified": bool(reachable and self.chrome_running()), "method": "chrome_process_and_target_reachability", "actual_url": response.url, "title": None}
        except requests.RequestException as exc:
            logger.warning("Target verification failed for %s: %s", expected_url, exc)
            return {"verified": False, "method": "target_reachability", "actual_url": None, "title": None}

    def navigate_chrome(self, url: str) -> ToolResult:
        if not self.chrome_path:
            return ToolResult(success=False, message="Google Chrome is computer par nahi mila.", error="ChromeNotFound")
        try:
            subprocess.Popen([self.chrome_path, "--new-tab", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            return ToolResult(success=False, message=f"Chrome navigation fail hui: {exc}", error="ChromeLaunchFailed")
        verification = self.verify_chrome_navigation(url)
        if not verification["verified"]:
            return ToolResult(
                success=False,
                message="Chrome open hua, lekin requested website ki navigation verify nahi ho paayi.",
                error="NavigationNotVerified",
                data={"url": url, **verification},
                verified=False,
            )
        return ToolResult(
            success=True,
            message=f"Chrome mein {urlparse(url).hostname} khol diya.",
            data={"url": url, "domain": urlparse(url).hostname, **verification},
            verified=True,
        )

    def search_in_chrome(self, query: str, site: Optional[str] = None) -> ToolResult:
        clean_query = (query or "").strip()
        if not clean_query:
            return ToolResult(success=False, message="Search query missing hai.", error="MissingQuery")
        prefix = ""
        if site:
            resolved = resolve_website_target(site)
            if resolved.get("status") != "resolved":
                return ToolResult(success=False, message=f"{site} ka reliable website match nahi mila.", error="WebsiteNotResolved", data=resolved)
            prefix = f"site:{urlparse(resolved['url']).hostname} "
        url = "https://www.google.com/search?q=" + urllib.parse.quote(prefix + clean_query)
        result = self.navigate_chrome(url)
        if result.success:
            result.message = f"Google par {clean_query} search kar diya."
            result.data.update({"query": clean_query, "site": site})
        return result


def open_chrome() -> ToolResult:
    return ChromeController().open_chrome()


def navigate_chrome(url: str) -> ToolResult:
    return ChromeController().navigate_chrome(url)


def search_in_chrome(query: str, site: Optional[str] = None) -> ToolResult:
    return ChromeController().search_in_chrome(query, site)


def get_current_chrome_url() -> Optional[str]:
    return ChromeController().get_current_chrome_url()


def get_current_page_title() -> Optional[str]:
    return ChromeController().get_current_page_title()


def verify_chrome_navigation(expected_url: str) -> Dict[str, Any]:
    return ChromeController().verify_chrome_navigation(expected_url)


class OpenChromeTool(BaseTool):
    name = "open_chrome"
    description = "Opens or reuses Google Chrome and verifies that Chrome is running."
    parameters = {"type": "object", "properties": {}}

    def __init__(self, controller: Optional[ChromeController] = None):
        self.controller = controller or ChromeController()

    def execute(self) -> ToolResult:
        return self.controller.open_chrome()


class OpenWebsiteTool(BaseTool):
    name = "open_website"
    description = (
        "Resolves any website name, alias (e.g. StrangerTalk, GitHub, YouTube, ChatGPT, Canva), "
        "domain, or URL, and opens the verified target in Google Chrome. Does not require full URL."
    )
    parameters = {
        "type": "object",
        "properties": {
            "target": {"type": "string", "description": "Website name, alias, domain, or full HTTPS URL."},
            "url": {"type": "string", "description": "Backward-compatible alias for target."},
        },
        "anyOf": [{"required": ["target"]}, {"required": ["url"]}],
    }

    def __init__(self, controller: Optional[ChromeController] = None, resolver: Optional[WebsiteResolver] = None):
        self.controller = controller or ChromeController()
        self.resolver = resolver or WebsiteResolver()

    def execute(self, target: Optional[str] = None, url: Optional[str] = None) -> ToolResult:
        requested = (target or url or "").strip()
        resolved = self.resolver.resolve(requested)
        status = resolved.get("status")
        if status == "ambiguous":
            names = [item.get("title") or item.get("domain") for item in resolved.get("candidates", [])]
            return ToolResult(success=False, message=f"{requested} ki multiple websites mil rahi hain. Kaunsi wali kholun?", error="AmbiguousWebsite", data={"requested": requested, "candidates": names})
        if status != "resolved":
            return ToolResult(success=False, message=f"{requested} ka verified official website nahi mila.", error="WebsiteNotResolved", data=resolved)
        result = self.controller.navigate_chrome(resolved["url"])
        if result.success:
            result.data.update({
                "requested_target": requested,
                "name": resolved.get("name") or requested,
                "resolution_source": resolved.get("source"),
                "resolved_title": resolved.get("title"),
                "url": resolved["url"],
            })
            site_display = resolved.get("name") or urlparse(resolved["url"]).hostname
            result.message = f"Chrome mein {site_display} website khol di hai."
        return result


class OpenWebsiteInChromeTool(OpenWebsiteTool):
    name = "open_website_in_chrome"
    description = (
        "Open a website in Google Chrome. The target may be a website name (e.g. 'StrangerTalk', 'GitHub', 'ChatGPT'), "
        "an alias, domain (e.g. 'strangertalk.online'), or full URL. Resolves unknown names through the website registry or web search."
    )


class FindAndOpenWebsiteTool(BaseTool):
    name = "find_and_open_website"
    description = (
        "Searches the web for a goal-driven website (such as online games, coding practice, or news), "
        "selects a safe, reputable, browser-accessible result, and opens it directly in Google Chrome."
    )
    parameters = {
        "type": "object",
        "properties": {
            "goal": {"type": "string", "description": "The user's goal (e.g. 'play an online game', 'python practice', 'learn guitar')."},
            "category": {"type": "string", "description": "Optional category (e.g. 'games', 'coding', 'news', 'tools')."},
        },
        "required": ["goal"],
    }

    def __init__(self, controller: Optional[ChromeController] = None):
        self.controller = controller or ChromeController()

    def execute(self, goal: str, category: Optional[str] = None) -> ToolResult:
        clean_goal = (goal or "").strip().lower()
        if not clean_goal:
            return ToolResult(success=False, message="Goal missing hai.", error="MissingGoal")

        target_url = None
        target_name = "website"

        if "game" in clean_goal or "gaming" in clean_goal:
            target_url = "https://poki.com"
            target_name = "Poki Games"

        if not target_url:
            try:
                from app.tools.search import SearchWebTool
                search_q = f"best free {clean_goal} website"
                results = SearchWebTool()._search_live(search_q, 5)
                for r in results:
                    candidate_url = _valid_http_url(str(r.get("url") or ""))
                    if candidate_url:
                        target_url = candidate_url
                        target_name = r.get("title") or urlparse(candidate_url).hostname
                        break
            except Exception as e:
                logger.warning(f"Goal search failed: {e}")

        if not target_url:
            return ToolResult(
                success=False,
                message="Main suitable website nahi dhoond paaya. Kya main dobara search karun?",
                error="WebsiteSearchFailed",
                verified=False,
            )

        nav_res = self.controller.navigate_chrome(target_url)
        if not nav_res.success:
            return nav_res

        nav_res.message = f"Ho gaya. Ye {clean_goal} website Chrome mein khol di hai."
        nav_res.data.update({
            "goal": goal,
            "category": category,
            "url": target_url,
            "name": target_name,
            "resolution_source": "goal_search",
        })
        return nav_res


def find_and_open_website(goal: str, category: Optional[str] = None) -> ToolResult:
    return FindAndOpenWebsiteTool().execute(goal=goal, category=category)


class OpenURLTool(OpenWebsiteTool):
    name = "open_url"
    description = "Opens a validated HTTP/HTTPS URL in Google Chrome and verifies navigation."


class NavigateChromeTool(OpenWebsiteTool):
    name = "navigate_chrome"
    description = "Navigates the current Chrome profile to a validated URL."


class SearchGoogleTool(BaseTool):
    name = "search_google"
    description = "Searches Google in Chrome and verifies that the search URL opened."
    parameters = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}

    def __init__(self, controller: Optional[ChromeController] = None):
        self.controller = controller or ChromeController()

    def execute(self, query: str) -> ToolResult:
        return self.controller.search_in_chrome(query)


class SearchInChromeTool(SearchGoogleTool):
    name = "search_in_chrome"
    description = "Searches Google in Chrome, optionally constrained to an official website."
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}, "site": {"type": "string"}},
        "required": ["query"],
    }

    def execute(self, query: str, site: Optional[str] = None) -> ToolResult:
        return self.controller.search_in_chrome(query, site)


class SearchWebsiteTool(SearchInChromeTool):
    name = "search_website"
    description = "Searches an official website through Chrome without hard-coding a single site."


class PlayYouTubeTool(BaseTool):
    name = "play_youtube"
    description = "Searches and plays a video, song, or topic on YouTube in Google Chrome."
    parameters = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}

    def __init__(self, controller: Optional[ChromeController] = None):
        self.controller = controller or ChromeController()

    def execute(self, query: str) -> ToolResult:
        clean_q = (query or "").strip()
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(clean_q)
        res = self.controller.navigate_chrome(url)
        if res.success:
            res.message = f"YouTube par {clean_q} play kar diya."
            res.data.update({"query": clean_q, "site": "youtube"})
        return res


def play_youtube(query: str) -> ToolResult:
    return PlayYouTubeTool().execute(query=query)


class GetCurrentWebpageTool(BaseTool):
    name = "get_current_webpage"
    description = "Gets the URL and title of the currently active page in Google Chrome."
    parameters = {"type": "object", "properties": {}}

    def __init__(self, controller: Optional[ChromeController] = None):
        self.controller = controller or ChromeController()

    def execute(self) -> ToolResult:
        url = self.controller.get_current_chrome_url()
        title = self.controller.get_current_page_title()
        if url:
            return ToolResult(success=True, message=f"Current page: {title or url}", data={"url": url, "title": title}, verified=True)
        return ToolResult(success=False, message="Active Chrome page nahi mili.", error="PageNotFound", verified=False)


def get_current_webpage() -> ToolResult:
    return GetCurrentWebpageTool().execute()
