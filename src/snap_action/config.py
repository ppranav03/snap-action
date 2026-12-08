"""Settings, loaded from environment variables and .env."""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # The shared secret your iPhone sends in the X-Auth-Token header.
    api_token: SecretStr = Field(min_length=16)
    gemini_api_key: SecretStr = Field(min_length=1)

    model: str = "gemini-3.5-flash-lite"
    # Used when the main model is overloaded, rate limited or too slow.
    # Set to an empty value to turn the fallback off.
    backup_model: str = "gemini-3.1-flash-lite"
    thinking_level: Literal["minimal", "low", "medium", "high"] = "low"
    timezone: str = "America/New_York"
    max_upload_bytes: int = 10 * 1024 * 1024
    # Per model call. Kept short so a backup attempt fits in the phone's wait.
    model_timeout_seconds: int = 25
    # How long a question waits for your answer.
    clarification_ttl_seconds: int = 15 * 60
    # Limits on one request: model calls, and actions returned.
    max_agent_steps: int = Field(default=4, ge=1, le=10)
    max_actions: int = Field(default=10, ge=1, le=50)
