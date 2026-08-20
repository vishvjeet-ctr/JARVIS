"""LLM provider abstraction for JARVIS.

OpenRouter is the primary gateway (OpenAI-compatible API).  The provider
normalizes OpenRouter responses into the JARVIS decision-dict format used by
the agent, so the rest of the pipeline (executor, TTS, memory) is unchanged.

Design contract (see spec):
    USER VOICE -> STT -> OPENROUTER -> INTENT/TOOL CALL -> ACTUAL TOOL
    -> TOOL RESULT -> OPENROUTER -> FINAL NATURAL RESPONSE -> ELEVENLABS

Never log API keys.  Every provider call is wrapped in a timeout so a slow or
unreachable gateway can never block JARVIS — callers must fall back.
"""
import json
import time
import logging
from typing import Any, Dict, List, Optional

from app.config import config

logger = logging.getLogger("JARVIS.LLM")

DEFAULT_TIMEOUT = 15


class LLMProviderError(Exception):
    """Raised when the upstream LLM gateway fails (network, auth, parse)."""


class LLMProvider:
    """Base class for LLM gateways. Subclasses implement chat() and tool_call()."""

    name = "base"

    def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        raise NotImplementedError

    def tool_call(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> Dict[str, Any]:
        raise NotImplementedError


class OpenRouterProvider(LLMProvider):
    """OpenRouter gateway via the OpenAI-compatible API."""

    name = "openrouter"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None,
                 base_url: Optional[str] = None):
        self.api_key = api_key or config.openrouter_api_key
        self.model = model or config.openrouter_model
        self.base_url = base_url or config.openrouter_base_url
        if not self.api_key:
            raise LLMProviderError("OpenRouter API key is not configured.")
        try:
            from openai import OpenAI
        except ImportError as e:
            raise LLMProviderError(f"openai package not installed: {e}")
        self._client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            max_retries=0,  # fail fast; JARVIS falls back instead of blocking
            default_headers={
                "HTTP-Referer": "https://github.com/jarvis-desktop",
                "X-Title": "JARVIS Desktop Assistant",
            },
        )

    # ------------------------------------------------------------------ chat
    def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        """Plain conversational completion. Returns the text content."""
        start = time.time()
        try:
            if stream:
                collected = []
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    stream=True,
                    timeout=DEFAULT_TIMEOUT,
                )
                for chunk in response:
                    if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                        collected.append(chunk.choices[0].delta.content)
                text = "".join(collected).strip()
            else:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    stream=False,
                    timeout=DEFAULT_TIMEOUT,
                )
                text = (response.choices[0].message.content or "").strip()
            logger.info(f"[PERF] OpenRouter chat: {round((time.time() - start) * 1000, 1)} ms")
            return text
        except Exception as e:
            logger.warning(f"OpenRouter chat failed: {e}")
            raise LLMProviderError(str(e)) from e

    # ------------------------------------------------------------- tool_call
    def tool_call(
        self,
        messages: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        tool_choice: str = "auto",
    ) -> Dict[str, Any]:
        """Returns either:
        {"kind": "tool_calls", "plan": [ {...step...} ]}
        or
        {"kind": "text", "content": "..."}
        """
        start = time.time()
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools if tools else None,
                tool_choice=tool_choice if tools else None,
                stream=False,
                timeout=DEFAULT_TIMEOUT,
            )
            logger.info(f"[PERF] OpenRouter tool_call: {round((time.time() - start) * 1000, 1)} ms")
        except Exception as e:
            logger.warning(f"OpenRouter tool_call failed: {e}")
            raise LLMProviderError(str(e)) from e

        choice = response.choices[0]
        message = choice.message

        if getattr(message, "tool_calls", None):
            plan = []
            for i, tc in enumerate(message.tool_calls, 1):
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                plan.append({
                    "step": i,
                    "tool": tc.function.name,
                    "args": args,
                    "description": f"Execute {tc.function.name}",
                })
            return {"kind": "tool_calls", "plan": plan}

        content = (getattr(message, "content", None) or "").strip()
        return {"kind": "text", "content": content}


def build_provider() -> Optional[LLMProvider]:
    """Creates the configured provider, or None when no LLM gateway is available.

    OpenRouter is the primary gateway; OpenAI/Gemini remain for backwards
    compatibility.  Returns None so callers fall back to the offline
    semantic intent engine (JARVIS keeps working without any API key).
    """
    if config.openrouter_api_key:
        try:
            return OpenRouterProvider()
        except LLMProviderError as e:
            logger.warning(f"OpenRouter provider unavailable: {e}")
    if config.llm_provider == "openai" and config.openai_api_key:
        return _OpenAICompatProvider("openai")
    if config.llm_provider in ("antigravity", "gemini") and config.gemini_api_key:
        return _OpenAICompatProvider("gemini")
    return None


class _OpenAICompatProvider(LLMProvider):
    """Adapter that lets legacy OpenAI/Gemini keys ride the same provider path.

    Kept intentionally thin: it delegates to the same OpenAI SDK plumbing used
    by the old _call_openai/_call_gemini helpers so nothing regresses.
    """

    def __init__(self, kind: str):
        self.kind = kind
        self.name = kind
        if kind == "openai":
            self.api_key = config.openai_api_key
            self.model = config.openai_model
            self.base_url = None
        else:
            self.api_key = config.gemini_api_key
            self.model = "gemini-1.5-flash"
            self.base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
        from openai import OpenAI
        self._client = (OpenAI(api_key=self.api_key, base_url=self.base_url, max_retries=0)
                        if self.base_url else OpenAI(api_key=self.api_key, max_retries=0))

    def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        resp = self._client.chat.completions.create(model=self.model, messages=messages, stream=False, timeout=DEFAULT_TIMEOUT)
        return (resp.choices[0].message.content or "").strip()

    def tool_call(self, messages, tools, tool_choice="auto") -> Dict[str, Any]:
        resp = self._client.chat.completions.create(
            model=self.model, messages=messages, tools=tools if tools else None,
            tool_choice=tool_choice if tools else None, stream=False, timeout=DEFAULT_TIMEOUT,
        )
        message = resp.choices[0].message
        if getattr(message, "tool_calls", None):
            plan = []
            for i, tc in enumerate(message.tool_calls, 1):
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                plan.append({"step": i, "tool": tc.function.name, "args": args if isinstance(args, dict) else {}, "description": f"Execute {tc.function.name}"})
            return {"kind": "tool_calls", "plan": plan}
        return {"kind": "text", "content": (getattr(message, "content", None) or "").strip()}
