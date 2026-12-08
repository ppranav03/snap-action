"""The only interface the rest of the app knows about a model vendor."""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.thought_tokens + other.thought_tokens,
            self.total_tokens + other.total_tokens,
        )


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class ModelTurn:
    calls: list[ToolCall]
    usage: Usage


class ProviderError(Exception):
    """The model call failed. `status_code` is the vendor's HTTP status, if any."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    @property
    def is_transient(self) -> bool:
        """Worth trying another model: timeouts, rate limits, server trouble.

        Errors such as a bad API key or a wrong model name are not, because
        hiding them behind a backup would hide a setup mistake.
        """
        code = self.status_code
        return code is None or code in (408, 429) or code >= 500


class AgentSession(Protocol):
    """One conversation. The provider keeps the history in its own format."""

    def send(
        self, results: list[ToolResult], feedback: str | None = None
    ) -> ModelTurn:
        """Send tool results (nothing on the first turn) and get the next calls."""
        ...


class VisionProvider(Protocol):
    model: str

    def start_session(
        self,
        *,
        image_jpeg: bytes | None,
        system_instruction: str,
        prompt: str,
        tools: list[ToolSpec],
    ) -> AgentSession: ...
