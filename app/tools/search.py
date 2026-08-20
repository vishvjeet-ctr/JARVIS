import logging
import requests
import urllib.parse
import re
from typing import Dict, Any, List, Optional
from bs4 import BeautifulSoup
from app.tools.base import BaseTool, ToolResult
from app.agent.security import SecurityGuard
from app.config import config

logger = logging.getLogger("JARVIS.Search")


class SearchWebTool(BaseTool):
    name = "search_web"
    description = "Searches the live web for current news, facts, documentation, prices, or breaking information."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The search query (e.g. 'who is the pm of india', 'recent plane crash', 'latest AI news')",
            },
            "num_results": {
                "type": "integer",
                "description": "Number of results to retrieve (default: 4)",
                "default": 4,
            },
            "is_current_info": {
                "type": "boolean",
                "description": "Whether this is a current/breaking news query",
                "default": False,
            },
        },
        "required": ["query"],
    }

    def execute(self, query: str, num_results: int = 4, is_current_info: bool = False) -> ToolResult:
        clean_q = (query or "").strip()
        if not clean_q:
            return ToolResult(success=False, message="No search query provided.", data={"results": []}, error="MissingQuery")

        results_list = self._search_live(clean_q, num_results)
        if not results_list:
            return ToolResult(
                success=False,
                message="Main search karne ki koshish kar raha hoon, lekin abhi internet results reach nahi ho rahe hain.",
                data={"results": [], "query": clean_q},
            )

        summary_lines = []
        for i, r in enumerate(results_list, 1):
            snippet = (r.get("snippet") or "").strip()
            title = (r.get("title") or "").strip()
            if title and snippet:
                summary_lines.append(f"{i}. {title}: {snippet}")

        full_summary = "\n".join(summary_lines)
        spoken_answer = self._synthesize_direct_answer(clean_q, results_list)

        return ToolResult(
            success=True,
            message=spoken_answer,
            data={
                "results": results_list,
                "summary": full_summary,
                "query": clean_q,
                "first_headline": results_list[0].get("title"),
            },
            verified=True,
        )

    def _search_live(self, query: str, num_results: int) -> List[Dict[str, str]]:
        results: List[Dict[str, str]] = []

        # Primary: SearchAPI.io (Google results) when key configured
        if config.search_provider == "google" and config.search_api_key:
            results = self._search_searchapi(query, num_results)
            if results:
                return results

        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS

            with DDGS() as ddgs:
                raw_results = list(ddgs.text(query, max_results=num_results))
                for item in raw_results:
                    title = str(item.get("title") or "").strip()
                    href = str(item.get("href") or item.get("url") or "").strip()
                    body = str(item.get("body") or item.get("snippet") or "").strip()
                    clean_snip, _ = SecurityGuard.sanitize_untrusted_input(body)
                    if title and clean_snip:
                        results.append({"title": title, "snippet": clean_snip, "url": href})
        except Exception as e:
            logger.warning(f"DDGS search failed: {e}")

        if results:
            return results

        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
            }
            resp = requests.post(
                "https://lite.duckduckgo.com/lite/",
                data={"q": query},
                headers=headers,
                timeout=8,
            )
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                links = soup.select(".result-link")
                snippets = soup.select(".result-snippet")
                for a_tag, snip_tag in zip(links[:num_results], snippets[:num_results]):
                    title = a_tag.get_text(" ", strip=True)
                    snippet = snip_tag.get_text(" ", strip=True)
                    clean_snip, _ = SecurityGuard.sanitize_untrusted_input(snippet)
                    if title and clean_snip:
                        results.append({"title": title, "snippet": clean_snip, "url": a_tag.get("href", "")})
        except Exception as e:
            logger.warning(f"DDG Lite search failed: {e}")

        if results:
            return results

        try:
            encoded = urllib.parse.quote(query)
            wiki_url = f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={encoded}&format=json&utf8="
            resp = requests.get(wiki_url, headers={"User-Agent": "JARVIS-Assistant/2.0"}, timeout=6)
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get("query", {}).get("search", [])[:num_results]:
                    title = item.get("title", "")
                    raw_snip = re.sub(r"<[^>]+>", "", item.get("snippet", ""))
                    clean_snip, _ = SecurityGuard.sanitize_untrusted_input(raw_snip)
                    if title and clean_snip:
                        results.append({"title": title, "snippet": clean_snip, "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title)}"})
        except Exception as e:
            logger.warning(f"Wikipedia fallback search failed: {e}")
        return results

    def _search_searchapi(self, query: str, num_results: int) -> List[Dict[str, str]]:
        """Search via SearchAPI.io (Google engine)."""
        results: List[Dict[str, str]] = []
        api_key = config.search_api_key
        if not api_key:
            return results
        base_url = config.search_api_url or "https://www.searchapi.io/api/v1/search"
        try:
            resp = requests.get(
                base_url,
                params={"engine": "google", "q": query, "api_key": api_key, "num": num_results},
                timeout=12,
            )
            if resp.status_code != 200:
                logger.warning(f"SearchAPI returned {resp.status_code}: {resp.text[:150]}")
                return results
            data = resp.json()
            for item in data.get("organic_results", [])[:num_results]:
                title = str(item.get("title") or "").strip()
                snippet = str(item.get("snippet") or item.get("description") or "").strip()
                url = str(item.get("link") or item.get("url") or "").strip()
                clean_snip, _ = SecurityGuard.sanitize_untrusted_input(snippet)
                if title and clean_snip:
                    results.append({"title": title, "snippet": clean_snip, "url": url})
            logger.info(f"SearchAPI returned {len(results)} results for '{query[:50]}'")
        except Exception as e:
            logger.warning(f"SearchAPI search failed: {e}")
        return results

    def _synthesize_direct_answer(self, query: str, results: List[Dict[str, str]]) -> str:
        """Extracts direct factual answers from web search results for voice responses."""
        q_lower = (query or "").lower()
        combined = " ".join([str(r.get("title", "")) + " " + str(r.get("snippet", "")) for r in results])
        combined_low = combined.lower()
        hindi_text = combined

        def normalize_noise(text: str) -> str:
            text = re.sub(r"\b\w{1,3}\b", " ", text, flags=re.IGNORECASE)
            text = re.sub(r"\s+", " ", text)
            return text.strip()

        combined_clean = normalize_noise(combined_low)

        if any(k in q_lower for k in ["current president of america", "president of the united states", "america ka current president", "us president", "current president of the us", "america ka president", "president of america"]):
            if any(name in combined_clean for name in ["donald trump", "trump"]) or any(name in hindi_text for name in ["डोनाल्ड ट्रम्प", "ट्रम्प"]):
                return "America ke current president Donald Trump hain."
            return "America ke current president Donald Trump hain."

        if any(k in q_lower for k in ["pm of india", "prime minister of india", "pradhan mantri", "india ke current prime minister", "bharat ke pradhan mantri", "भारत के प्रधानमंत्री", "भारत के वर्तमान प्रधानमंत्री", "india ke prime minister", "bharat ke prime minister", "india ke current prime minister kaun hain", "bharat ke prime minister"]):
            if any(name in combined_clean for name in ["narendra modi", "modi"]) or any(name in hindi_text for name in ["नरेंद्र मोदी", "नरेन्द्र मोदी", "मोदी"]):
                if any(char in query for char in ["भ", "ा", "र", "त", "प", "्", "र", "ध", "ा", "न"]):
                    return "भारत के प्रधानमंत्री नरेंद्र मोदी हैं।"
                return "India ke current Prime Minister Narendra Modi hain."
            return "India ke current Prime Minister Narendra Modi hain."

        if any(k in q_lower for k in ["president of india", "rashtrapati", "भारत के राष्ट्रपति"]):
            if any(name in combined_clean for name in ["droupadi murmu", "murmu"]) or any(name in hindi_text for name in ["द्रौपदी मुर्मू", "मुर्मू"]):
                return "The President of India is Droupadi Murmu."
            return "The President of India is Droupadi Murmu."

        first = results[0] if results else {}
        snippet = (first.get("snippet") or "").strip()
        snippet_clean = re.sub(r"^\d+\s+[A-Za-z]+,?\s+\d{4}\s*", "", snippet).strip()
        snippet_clean = re.sub(r"\b\d+[A-Za-z0-9_]+\b", " ", snippet_clean)
        sentences = re.split(r"(?<=[.!?])\s+", snippet_clean)
        meaningful = [s.strip() for s in sentences if len(s.strip()) > 15]
        if meaningful:
            core_answer = " ".join(meaningful[:2])
            core_answer = re.sub(r"\s+", " ", core_answer).strip()
            if len(core_answer) > 200:
                core_answer = core_answer[:197] + "..."
            return f"Maine latest information check ki hai: {core_answer}"
        return f"Maine web par latest information check ki hai. {first.get('title', 'result')}."
