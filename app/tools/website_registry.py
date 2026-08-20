"""Local website alias registry and universal resolution engine for JARVIS."""

import json
import logging
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.config import DATA_DIR

logger = logging.getLogger("JARVIS.WebsiteRegistry")

REGISTRY_PATH = DATA_DIR / "website_registry.json"

DEFAULT_REGISTRY: Dict[str, Dict[str, Any]] = {
    "StrangerTalk": {
        "url": "https://strangertalk.online",
        "aliases": ["stranger talk", "strangertalk", "strangertalk online", "stranger talk online"],
    },
    "YouTube": {
        "url": "https://www.youtube.com",
        "aliases": ["youtube", "you tube", "yt", "youtube.com"],
    },
    "GitHub": {
        "url": "https://github.com",
        "aliases": ["github", "git hub", "git", "github.com"],
    },
    "ChatGPT": {
        "url": "https://chatgpt.com",
        "aliases": ["chatgpt", "chat gpt", "openai chat", "chatgpt.com", "chat gpt open ai"],
    },
    "Google": {
        "url": "https://www.google.com",
        "aliases": ["google", "google search", "google.com"],
    },
    "Wikipedia": {
        "url": "https://www.wikipedia.org",
        "aliases": ["wikipedia", "wiki", "wikipedia.org"],
    },
    "Amazon": {
        "url": "https://www.amazon.in",
        "aliases": ["amazon", "amazon shopping", "amazon.in", "amazon.com"],
    },
    "Spotify": {
        "url": "https://open.spotify.com",
        "aliases": ["spotify", "spotify web", "spotify player", "open.spotify.com"],
    },
    "Canva": {
        "url": "https://www.canva.com",
        "aliases": ["canva", "canva design", "canva.com"],
    },
    "Netflix": {
        "url": "https://www.netflix.com",
        "aliases": ["netflix", "netflix.com"],
    },
    "Reddit": {
        "url": "https://www.reddit.com",
        "aliases": ["reddit", "reddit.com"],
    },
    "LinkedIn": {
        "url": "https://www.linkedin.com",
        "aliases": ["linkedin", "linked in", "linkedin.com"],
    },
    "Twitter": {
        "url": "https://x.com",
        "aliases": ["twitter", "x", "x.com", "twitter.com"],
    },
    "Gmail": {
        "url": "https://mail.google.com",
        "aliases": ["gmail", "google mail", "mail.google.com"],
    },
    "Google Drive": {
        "url": "https://drive.google.com",
        "aliases": ["google drive", "drive", "gdrive", "drive.google.com"],
    },
    "Stack Overflow": {
        "url": "https://stackoverflow.com",
        "aliases": ["stack overflow", "stackoverflow", "stackoverflow.com"],
    },
    "Poki": {
        "url": "https://poki.com",
        "aliases": ["poki", "poki games", "poki.com", "online games poki", "online game", "free online games"],
    },
    "CrazyGames": {
        "url": "https://www.crazygames.com",
        "aliases": ["crazygames", "crazy games", "crazygames.com"],
    },
    "LeetCode": {
        "url": "https://leetcode.com",
        "aliases": ["leetcode", "leet code", "leetcode.com"],
    },
    "HackerRank": {
        "url": "https://www.hackerrank.com",
        "aliases": ["hackerrank", "hacker rank", "hackerrank.com"],
    },
    "RGPV": {
        "url": "https://www.rgpv.ac.in",
        "aliases": ["rgpv", "rgpv portal", "rgpv.ac.in"],
    },
}


def _normalise_str(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s.-]", " ", (value or "").casefold())
    return re.sub(r"\s+", " ", cleaned).strip()


def _valid_http_url(value: str) -> Optional[str]:
    candidate = (value or "").strip()
    if not candidate or any(char.isspace() for char in candidate):
        return None
    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        candidate = "https://" + candidate
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    hostname = parsed.hostname.casefold()
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return candidate
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", hostname):
        return None
    return urllib.parse.urlunparse(("https", parsed.netloc, parsed.path or "", parsed.params, parsed.query, ""))


def _looks_like_domain(value: str) -> bool:
    text = (value or "").strip().casefold()
    return bool(re.fullmatch(r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:[/#?][^\s]*)?", text))


class WebsiteRegistry:
    """Loads and manages the local website aliases registry."""

    def __init__(self, registry_file: Path = REGISTRY_PATH):
        self.registry_file = registry_file
        self.registry: Dict[str, Dict[str, Any]] = dict(DEFAULT_REGISTRY)
        self._load_registry()

    def _load_registry(self):
        if self.registry_file.exists():
            try:
                with open(self.registry_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        self.registry.update(data)
                        logger.info(f"Loaded {len(self.registry)} websites from registry file.")
            except Exception as e:
                logger.warning(f"Failed to load website registry from file: {e}")
        else:
            self._save_registry()

    def _save_registry(self):
        try:
            self.registry_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.registry_file, "w", encoding="utf-8") as f:
                json.dump(self.registry, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save website registry to file: {e}")

    def get_by_name_or_alias(self, target: str) -> Optional[Dict[str, Any]]:
        query = _normalise_str(target)
        if not query:
            return None

        # 1. Exact canonical name match
        for name, data in self.registry.items():
            if _normalise_str(name) == query:
                return {"name": name, "url": data["url"], "confidence": 0.99, "source": "registry"}

        # 2. Exact alias match
        for name, data in self.registry.items():
            aliases = [_normalise_str(a) for a in data.get("aliases", [])]
            if query in aliases:
                return {"name": name, "url": data["url"], "confidence": 0.99, "source": "registry"}

        # 3. Normalized token match (e.g. "stranger talk" -> "strangertalk")
        q_compact = query.replace(" ", "")
        for name, data in self.registry.items():
            if _normalise_str(name).replace(" ", "") == q_compact:
                return {"name": name, "url": data["url"], "confidence": 0.98, "source": "registry"}
            for alias in data.get("aliases", []):
                if _normalise_str(alias).replace(" ", "") == q_compact:
                    return {"name": name, "url": data["url"], "confidence": 0.98, "source": "registry"}

        return None

    def add_website(self, name: str, url: str, aliases: Optional[List[str]] = None) -> None:
        valid = _valid_http_url(url)
        if not valid:
            raise ValueError(f"Invalid URL: {url}")
        self.registry[name] = {
            "url": valid,
            "aliases": aliases or [name.lower()],
        }
        self._save_registry()


# Singleton registry instance
website_registry = WebsiteRegistry()


def resolve_website(target: str) -> Dict[str, Any]:
    """Universal website resolver accepting website names, aliases, domains, or full URLs.

    Returns:
        {
            "name": str,
            "url": str,
            "confidence": float,
            "source": "direct_url" | "registry" | "web_search",
            "title": str (optional),
            "status": "resolved" | "ambiguous" | "not_found" | "invalid"
        }
    """
    raw = (target or "").strip()
    if not raw:
        return {"status": "invalid", "error": "MissingWebsite"}

    # 1. Direct URL or domain check
    if _looks_like_domain(raw) or raw.startswith(("http://", "https://")):
        direct = _valid_http_url(raw)
        if direct:
            domain = (urlparse(direct).hostname or "").removeprefix("www.")
            return {
                "status": "resolved",
                "name": domain,
                "url": direct,
                "confidence": 1.0,
                "source": "direct_url",
                "title": domain,
            }

    # 2. Local Website Registry check (aliases & canonical names)
    matched = website_registry.get_by_name_or_alias(raw)
    if matched:
        domain = (urlparse(matched["url"]).hostname or "").removeprefix("www.")
        return {
            "status": "resolved",
            "name": matched["name"],
            "url": matched["url"],
            "confidence": matched["confidence"],
            "source": matched["source"],
            "title": matched["name"],
            "domain": domain,
        }

    # 3. Live Web Search fallback
    try:
        from app.tools.search import SearchWebTool

        results = SearchWebTool()._search_live(f"{raw} official website", 5)
    except Exception as exc:
        logger.warning(f"Web search resolution failed for {raw!r}: {exc}")
        results = []

    target_key = _normalise_str(raw).replace(" ", "")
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
            "name": raw,
            "url": best["url"],
            "title": best["title"],
            "confidence": round(best["score"], 2),
            "source": "web_search",
            "domain": best["domain"],
            "candidates": scored[:3],
        }
    if scored:
        return {"status": "ambiguous", "candidates": scored[:3], "target": raw}
    return {"status": "not_found", "target": raw}
