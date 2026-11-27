"""The FastAPI application."""

import logging
import secrets
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from .agent import AgentError, AgentStats, run_agent
from .config import Settings
from .images import BadImageError, prepare_image
from .providers.base import ProviderError, VisionProvider
from .providers.gemini import GeminiProvider
from .uploads import read_first_file

logger = logging.getLogger("snap_action")


def _configure_logging() -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def create_app(
    settings: Settings | None = None, provider: VisionProvider | None = None
) -> FastAPI:
    """Build the app. Tests pass in their own settings and a fake provider."""
    _configure_logging()
    settings = settings or Settings()
    provider = provider or GeminiProvider(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.model,
        thinking_level=settings.thinking_level,
        timeout_seconds=settings.model_timeout_seconds,
    )
    zone = ZoneInfo(settings.timezone)  # fails at startup if misspelled
    expected_token = settings.api_token.get_secret_value().encode()

    app = FastAPI(title="Snap Action", docs_url=None, redoc_url=None, openapi_url=None)

    def require_token(x_auth_token: str = Header(default="")) -> None:
        # compare_digest takes the same time however wrong the guess is.
        if not secrets.compare_digest(x_auth_token.encode(), expected_token):
            raise HTTPException(401, "Missing or invalid X-Auth-Token header")

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    # The dependency runs before the body is read, so strangers upload nothing.
    @app.post("/analyze", dependencies=[Depends(require_token)])
    async def analyze(request: Request) -> dict:
        request_id = uuid.uuid4().hex[:8]
        started = time.perf_counter()
        status = "error"
        model_ms = 0
        stats = AgentStats()
        try:
            upload = await read_first_file(request, settings.max_upload_bytes)
            try:
                image = await run_in_threadpool(prepare_image, upload)
            except BadImageError as exc:
                raise HTTPException(415, str(exc)) from exc

            model_started = time.perf_counter()
            try:
                result = await run_in_threadpool(
                    run_agent,
                    provider,
                    image,
                    now=datetime.now(zone),
                    zone=zone,
                    max_steps=settings.max_agent_steps,
                    max_actions=settings.max_actions,
                    stats=stats,
                )
            except ProviderError as exc:
                logger.warning("request=%s provider_error=%s", request_id, exc)
                if exc.status_code == 429:
                    raise HTTPException(
                        429, "Model rate limit reached. Try again later."
                    ) from exc
                if exc.status_code == 503:
                    raise HTTPException(
                        503, "The model is overloaded. Try again shortly."
                    ) from exc
                raise HTTPException(502, "The model request failed") from exc
            except AgentError as exc:
                raise HTTPException(502, str(exc)) from exc
            finally:
                model_ms = round((time.perf_counter() - model_started) * 1000)

            status = "ok"
            return {
                "request_id": request_id,
                "actions": [a.model_dump(mode="json") for a in result.actions],
                "rejected_calls": result.rejected_calls,
                "step_limit_reached": result.step_limit_reached,
            }
        except HTTPException as exc:
            status = str(exc.status_code)
            raise
        finally:
            if stats.validation_errors:
                logger.warning(
                    "request=%s invalid_fields=%s", request_id, stats.validation_errors
                )
            logger.info(
                "request=%s status=%s model=%s total_ms=%d model_ms=%d steps=%d "
                "input_tokens=%d output_tokens=%d thought_tokens=%d total_tokens=%d",
                request_id,
                status,
                provider.model,
                round((time.perf_counter() - started) * 1000),
                model_ms,
                stats.steps,
                stats.usage.input_tokens,
                stats.usage.output_tokens,
                stats.usage.thought_tokens,
                stats.usage.total_tokens,
            )

    return app
