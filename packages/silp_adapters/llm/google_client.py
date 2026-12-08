"""Native Google Generative AI client using google.genai SDK."""

import asyncio
import logging
from typing import Any

from google import genai
from google.genai import types

from silp_adapters.llm.client import LLMResponse
from silp_core.errors import PermanentLLMError, TransientLLMError

log = logging.getLogger("silp.google")

# Fallback models tried in order when the primary is overloaded (503/429).
# The "-latest" aliases follow Google's current models, so they do not get retired under us.
_FALLBACK_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-flash-latest",
]


class GoogleGenAIClient:
    """Native Google Generative AI client with automatic model fallback on 503."""

    def __init__(self, api_key: str, max_tokens: int = 4000) -> None:
        self._client = genai.Client(api_key=api_key)
        self._max_tokens = max_tokens

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> LLMResponse:
        """Try the requested model, then fallbacks if it returns 503/429."""
        # Build the full list: primary model first, then fallbacks (skip if same)
        candidates = [model] + [m for m in _FALLBACK_MODELS if m != model]
        last_exc: Exception | None = None

        for candidate in candidates:
            try:
                return await self._call(candidate, messages, json_schema)
            except TransientLLMError as exc:
                last_exc = exc
                log.warning("Google model %s overloaded, trying next fallback", candidate)
                await asyncio.sleep(1)
                continue
            except PermanentLLMError as exc:
                if candidate == model:
                    raise  # the configured model itself is wrong: say so
                # a broken fallback must not hide that the real problem was overload
                log.warning("Google fallback %s unusable, skipping: %s", candidate, exc)
                continue

        raise TransientLLMError(f"All Google models overloaded: {last_exc}") from last_exc

    async def _call(
        self,
        model: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
    ) -> LLMResponse:
        try:
            # Convert OpenAI-style messages to Google format
            contents = []
            for msg in messages:
                role = "user" if msg["role"] in ("user", "system") else "model"
                contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))

            config = types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=self._max_tokens,
            )
            if json_schema is not None:
                config.response_mime_type = "application/json"

            response = await self._client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )

            text = response.text if response.text else ""
            usage = response.usage_metadata
            prompt_tokens = (usage.prompt_token_count or 0) if usage else 0
            completion_tokens = (usage.candidates_token_count or 0) if usage else 0

            return LLMResponse(
                text=text,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=None,
            )

        except Exception as exc:
            error_msg = str(exc).lower()
            if any(x in error_msg for x in ["503", "unavailable", "timeout", "overload", "429"]):
                raise TransientLLMError(f"Google API transient error: {exc}") from exc
            raise PermanentLLMError(f"Google API error: {exc}") from exc
