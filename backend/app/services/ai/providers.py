"""Model access (Google Gemini) behind small protocols, so prompts, retrieval and storage stay testable.

Only this module talks to model APIs. Chat can optionally fail over to a second FREE
OpenAI-compatible provider (e.g. Groq's free plan); there is never a paid fallback.
Tests install fakes with `set_providers`.
"""
from __future__ import annotations

import contextvars
import json
import logging
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal, Protocol

from app.core.config import get_settings
from app.services.ai.errors import (
    AIError,
    AIModelUnavailableError,
    AINotConfiguredError,
    AIProviderError,
    AIQuotaError,
    AITimeoutError,
)

logger = logging.getLogger(__name__)

# Which chat model actually produced the last completion in this request/thread context.
_last_chat: contextvars.ContextVar[tuple[str, bool] | None] = contextvars.ContextVar("last_chat", default=None)


def last_chat_model() -> tuple[str | None, bool]:
    """(model that answered, whether a fallback provider was used) for the current context."""
    value = _last_chat.get()
    return (value[0], value[1]) if value else (None, False)


class _StrictJSONRejected(Exception):
    """Internal: the provider's JSON-mode validator rejected the model output."""


def _error_code(response: Any) -> str | None:
    try:
        error = response.json().get("error") or {}
        return str(error.get("code"))[:60] if error.get("code") else None
    except (ValueError, AttributeError):
        return None


def reset_last_chat() -> None:
    _last_chat.set(None)


def _record_chat(model: str, fallback: bool = False) -> None:
    _last_chat.set((model, fallback))


EmbeddingTask = Literal["document", "query"]


class EmbeddingProvider(Protocol):
    model: str
    dimensions: int

    def embed(self, texts: list[str], task: EmbeddingTask = "document", titles: list[str] | None = None) -> list[list[float]]: ...


class ChatProvider(Protocol):
    model: str

    def complete_json(
        self, system: str, user: str, max_tokens: int = 3000, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


# Gemini

@lru_cache
def _gemini_client():  # noqa: ANN202
    from google import genai
    from google.genai import types

    settings = get_settings()
    return genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(
            timeout=int(settings.gemini_timeout_seconds * 1000),
            # Retry transient server errors only. 429 (quota) is NOT retried: on the free tier that
            # usually means a per-minute/day limit and hammering it wastes the remaining quota.
            retry_options=types.HttpRetryOptions(
                attempts=max(1, settings.gemini_max_retries + 1),
                initial_delay=1.0,
                max_delay=8.0,
                http_status_codes=[500, 502, 503, 504],
            ),
        ),
    )


def translate_gemini_error(exc: Exception, model: str) -> Exception:
    """Map SDK/network errors to user-safe AIError subclasses (no keys or raw payloads)."""
    import httpx
    from google.genai import errors as genai_errors

    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return AITimeoutError()
    if isinstance(exc, genai_errors.APIError):
        code = int(getattr(exc, "code", 0) or 0)
        status = str(getattr(exc, "status", "") or "")
        logger.warning("Gemini API error: code=%s status=%s model=%s", code, status, model)
        if code == 429 or status == "RESOURCE_EXHAUSTED":
            return AIQuotaError()
        if code in (401, 403) or status in {"UNAUTHENTICATED", "PERMISSION_DENIED"}:
            return AIProviderError("The Gemini API rejected the configured API key (check GEMINI_API_KEY).")
        if code == 404 or status == "NOT_FOUND":
            return AIModelUnavailableError(
                f"The configured Gemini model '{model}' is not available. Check GEMINI_CHAT_MODEL / GEMINI_EMBEDDING_MODEL."
            )
        if code == 400 and "model" in str(getattr(exc, "message", "")).lower():
            return AIModelUnavailableError(f"The Gemini model '{model}' rejected the request configuration.")
        if code >= 500:
            return AIProviderError("The Gemini API is temporarily unavailable. Please try again.")
        return AIProviderError("The Gemini API request failed.")
    if isinstance(exc, httpx.HTTPError):
        logger.warning("Network error calling Gemini: %s", type(exc).__name__)
        return AIProviderError("Could not reach the Gemini API. Check your network connection.")
    logger.warning("Unexpected Gemini client error: %s", type(exc).__name__)
    return AIProviderError("The AI provider request failed.")


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    return [v / norm for v in vector] if norm else vector


@dataclass
class GeminiEmbeddingProvider:
    model: str
    dimensions: int
    batch_size: int = 50

    def _format(self, text: str, task: EmbeddingTask, title: str | None) -> str:
        if self.model.startswith("gemini-embedding-2"):
            # gemini-embedding-2 takes task instructions as text prefixes (no task_type parameter).
            if task == "query":
                return f"task: search result | query: {text}"
            return f"title: {title or 'none'} | text: {text}"
        return text

    def embed(
        self, texts: list[str], task: EmbeddingTask = "document", titles: list[str] | None = None
    ) -> list[list[float]]:
        from google.genai import types

        client = _gemini_client()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            batch_titles = (titles or [None] * len(texts))[start : start + self.batch_size]
            # One Content per passage: gemini-embedding-2 aggregates plain multi-string input into a
            # SINGLE embedding, which would silently corrupt the index.
            contents = [
                types.Content(parts=[types.Part(text=self._format(text[:20000], task, title))])
                for text, title in zip(batch, batch_titles)
            ]
            config: dict[str, Any] = {"output_dimensionality": self.dimensions}
            if not self.model.startswith("gemini-embedding-2"):
                config["task_type"] = "RETRIEVAL_QUERY" if task == "query" else "RETRIEVAL_DOCUMENT"
            try:
                response = client.models.embed_content(
                    model=self.model, contents=contents, config=types.EmbedContentConfig(**config)
                )
            except Exception as exc:  # noqa: BLE001
                raise translate_gemini_error(exc, self.model) from exc
            embeddings = list(response.embeddings or [])
            if len(embeddings) != len(batch):
                raise AIProviderError("The Gemini API returned an unexpected number of embeddings.")
            for embedding in embeddings:
                values = list(embedding.values or [])
                if len(values) != self.dimensions:
                    raise AIProviderError(
                        f"The embedding model returned {len(values)} dimensions; {self.dimensions} are required."
                    )
                vectors.append(_normalize(values))
        return vectors


@dataclass
class GeminiChatProvider:
    model: str

    def complete_json(
        self, system: str, user: str, max_tokens: int = 3000, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            max_output_tokens=max_tokens,
            temperature=0.2,
        )
        try:
            response = _gemini_client().models.generate_content(model=self.model, contents=user, config=config)
        except Exception as exc:  # noqa: BLE001
            raise translate_gemini_error(exc, self.model) from exc

        candidates = list(getattr(response, "candidates", None) or [])
        finish = str(getattr(candidates[0], "finish_reason", "") or "") if candidates else ""
        if not candidates or any(flag in finish for flag in ("SAFETY", "BLOCKLIST", "PROHIBITED", "RECITATION")):
            raise AIProviderError("The Gemini API declined to answer this request.")
        content = (getattr(response, "text", None) or "").strip()
        if not content:
            raise AIProviderError("The Gemini API returned an empty response.")
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            if "MAX_TOKENS" in finish:
                raise AIProviderError("The AI response was too long and was cut off. Try a narrower request.") from exc
            raise AIProviderError("The AI provider returned an unreadable response.") from exc
        if not isinstance(data, dict):
            raise AIProviderError("The AI provider returned an unexpected response.")
        _record_chat(self.model)
        return data


def _parse_json_object(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise AIProviderError("The AI provider returned an unreadable response.") from exc
    if not isinstance(data, dict):
        raise AIProviderError("The AI provider returned an unexpected response.")
    return data


@dataclass
class OpenAICompatibleChatProvider:
    """Chat via any OpenAI-compatible endpoint (Groq, OpenRouter, a local Ollama...) over plain httpx."""

    model: str
    base_url: str
    api_key: str
    timeout: float = 60.0
    name: str = "fallback"

    def complete_json(
        self, system: str, user: str, max_tokens: int = 3000, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        try:
            return self._post(body)
        except _StrictJSONRejected:
            # The provider's strict JSON validator rejected the generation; retry once in plain mode
            # and parse the JSON object ourselves (the result is verified downstream as usual).
            body.pop("response_format")
            return self._post(body)

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        import httpx

        try:
            response = httpx.post(
                f"{self.base_url.rstrip('/')}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise AITimeoutError() from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("Could not reach the fallback AI provider.") from exc
        code = response.status_code
        if code == 429:
            raise AIQuotaError()
        if code in (401, 403):
            raise AIProviderError("The fallback AI provider rejected FALLBACK_CHAT_API_KEY.")
        if code == 404:
            raise AIModelUnavailableError(f"The fallback model '{self.model}' is not available. Check FALLBACK_CHAT_MODEL.")
        if code >= 400:
            error_code = _error_code(response)
            logger.warning("Fallback chat error: status=%s code=%s model=%s", code, error_code, self.model)
            if code == 400 and error_code == "json_validate_failed" and "response_format" in body:
                raise _StrictJSONRejected()
            raise AIProviderError("The fallback AI provider request failed.")
        try:
            choice = response.json()["choices"][0]
            content = choice["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIProviderError("The fallback AI provider returned an unexpected response.") from exc
        if choice.get("finish_reason") == "length":
            raise AIProviderError("The AI response was too long and was cut off. Try a narrower request.")
        data = _parse_json_object(content)
        _record_chat(self.model)
        return data


@dataclass
class FailoverChatProvider:
    """Try each provider in order; move on only for provider-side failures (quota, outage, timeout)."""

    providers: list[Any]

    @property
    def model(self) -> str:
        return " → ".join(p.model for p in self.providers)

    def complete_json(
        self, system: str, user: str, max_tokens: int = 3000, schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        last: AIError | None = None
        for index, provider in enumerate(self.providers):
            try:
                result = provider.complete_json(system, user, max_tokens, schema)
                _record_chat(provider.model, fallback=index > 0)
                return result
            except (AIQuotaError, AITimeoutError, AIModelUnavailableError, AIProviderError) as exc:
                logger.warning("Chat provider %s failed (%s); trying next.", provider.model, type(exc).__name__)
                last = exc
        assert last is not None
        raise last


# Provider registry

_overrides: dict[str, Any] = {}


def set_providers(
    embedding: EmbeddingProvider | None = None,
    chat: ChatProvider | None = None,
    verifier: ChatProvider | None = None,
) -> None:
    """Test hook: install fake providers (pass nothing to reset)."""
    _overrides.clear()
    if embedding is not None:
        _overrides["embedding"] = embedding
    if chat is not None:
        _overrides["chat"] = chat
    if verifier is not None:
        _overrides["verifier"] = verifier


@lru_cache
def _default_embedding() -> EmbeddingProvider | None:
    s = get_settings()
    if not s.gemini_configured:
        return None
    return GeminiEmbeddingProvider(s.gemini_embedding_model, s.embedding_dimensions, s.gemini_embedding_batch_size)


@lru_cache
def _default_chat() -> ChatProvider | None:
    s = get_settings()
    chain: list[Any] = []
    if s.gemini_configured:
        chain.append(GeminiChatProvider(s.gemini_chat_model))
    if s.fallback_configured:
        chain.append(
            OpenAICompatibleChatProvider(
                s.fallback_chat_model, s.fallback_chat_base_url, s.fallback_chat_api_key, s.gemini_timeout_seconds
            )
        )
    if not chain:
        return None
    return chain[0] if len(chain) == 1 else FailoverChatProvider(chain)


def get_embedding_provider() -> EmbeddingProvider | None:
    """None when no key is configured: callers fall back to keyword retrieval."""
    return _overrides.get("embedding") or _default_embedding()


def get_chat_provider() -> ChatProvider:
    provider = _overrides.get("chat") or _default_chat()
    if provider is None:
        raise AINotConfiguredError()
    return provider


def get_verifier_provider() -> ChatProvider:
    """Model used for semantic claim verification (same free chain as generation by default)."""
    return _overrides.get("verifier") or get_chat_provider()


def chat_configured() -> bool:
    return bool(_overrides.get("chat") or _default_chat())
