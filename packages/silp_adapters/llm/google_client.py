"""Native Google Generative AI client using google.genai SDK."""

from typing import Any

from google import genai
from google.genai import types

from silp_adapters.llm.client import LLMResponse
from silp_core.errors import PermanentLLMError, TransientLLMError


class GoogleGenAIClient:
    """Native Google Generative AI client - more reliable than OpenAI compatibility layer."""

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
        """Run one chat completion using native Google SDK."""
        try:
            # Convert OpenAI-style messages to Google format
            contents = []
            for msg in messages:
                role = "user" if msg["role"] in ("user", "system") else "model"
                contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))

            # Create generation config
            config = types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=self._max_tokens,
            )

            # For structured output, add response_mime_type
            if json_schema is not None:
                config.response_mime_type = "application/json"

            # Generate content
            response = await self._client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )

            # Extract text
            text = response.text if response.text else ""

            # Extract token usage (if available)
            usage = response.usage_metadata
            prompt_tokens = usage.prompt_token_count if usage else 0
            completion_tokens = usage.candidates_token_count if usage else 0

            return LLMResponse(
                text=text,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=None,  # Google AI doesn't report cost
            )

        except Exception as exc:
            error_msg = str(exc).lower()
            # Check for transient errors
            if any(x in error_msg for x in ["503", "unavailable", "timeout", "overload", "429"]):
                raise TransientLLMError(f"Google API transient error: {exc}") from exc
            # Permanent errors (auth, invalid model, etc.)
            raise PermanentLLMError(f"Google API error: {exc}") from exc
