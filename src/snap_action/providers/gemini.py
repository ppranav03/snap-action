"""Gemini implementation of VisionProvider, using the Interactions API."""

import base64
from typing import Any

from google import genai
from google.genai import types

from .base import ModelTurn, ProviderError, ToolCall, ToolResult, ToolSpec, Usage


class GeminiProvider:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        thinking_level: str,
        timeout_seconds: int,
        attempts: int = 2,
        client: Any = None,
    ) -> None:
        self.model = model
        self._thinking_level = thinking_level
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,  # milliseconds
                # Each attempt counts against the free quota.
                retry_options=types.HttpRetryOptions(attempts=attempts),
            ),
        )

    def start_session(
        self,
        *,
        image_jpeg: bytes | None,
        system_instruction: str,
        prompt: str,
        tools: list[ToolSpec],
    ) -> "GeminiSession":
        content = [{"type": "text", "text": prompt}]
        if image_jpeg is not None:
            content.append(
                {
                    "type": "image",
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(image_jpeg).decode("ascii"),
                }
            )
        first_step = {"type": "user_input", "content": content}
        request = {
            "model": self.model,
            "system_instruction": system_instruction,
            "tools": [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
                for tool in tools
            ],
            "generation_config": {
                "thinking_level": self._thinking_level,
                "tool_choice": "auto",
            },
            # Don't keep this request in Google's interaction history.
            "store": False,
        }
        return GeminiSession(self._client, request, first_step)


class GeminiSession:
    """With store=False Google remembers nothing, so we resend the whole history."""

    def __init__(self, client: Any, request: dict, first_step: dict) -> None:
        self._client = client
        self._request = request
        self._history: list[dict] = [first_step]

    def send(
        self, results: list[ToolResult], feedback: str | None = None
    ) -> ModelTurn:
        for result in results:
            self._history.append(
                {
                    "type": "function_result",
                    "call_id": result.call_id,
                    "name": result.name,
                    "result": [{"type": "text", "text": result.content}],
                    "is_error": result.is_error,
                }
            )
        if feedback:
            self._history.append(
                {"type": "user_input", "content": [{"type": "text", "text": feedback}]}
            )

        try:
            interaction = self._client.interactions.create(
                input=list(self._history), **self._request
            )
        except Exception as exc:
            raise ProviderError(
                f"{type(exc).__name__}: {str(exc)[:500]}",
                status_code=getattr(exc, "status_code", None),
            ) from exc

        # "requires_action" means the model is waiting for our tool results.
        if interaction.status not in ("completed", "requires_action"):
            raise ProviderError(f"Model returned status '{interaction.status}'")

        calls = []
        for step in interaction.steps or []:
            # Echo the model's steps back unchanged (includes thought signatures).
            self._history.append(
                step.model_dump(mode="json", by_alias=True, exclude_none=True)
            )
            if step.type == "function_call":
                calls.append(ToolCall(step.id, step.name, dict(step.arguments)))

        usage = interaction.usage
        return ModelTurn(
            calls=calls,
            usage=Usage(
                input_tokens=getattr(usage, "total_input_tokens", None) or 0,
                output_tokens=getattr(usage, "total_output_tokens", None) or 0,
                thought_tokens=getattr(usage, "total_thought_tokens", None) or 0,
                total_tokens=getattr(usage, "total_tokens", None) or 0,
            ),
        )
