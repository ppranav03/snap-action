"""The FastAPI application."""

import logging
import secrets
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError

from .actions import Clarification
from .agent import (
    AgentError,
    AgentResult,
    AgentStats,
    Task,
    build_prompt,
    run_with_fallback,
)
from .config import Settings
from .followup import Pending, PendingStore, answer_question, next_pending
from .images import BadImageError, prepare_image
from .phone import to_phone
from .providers.base import ProviderError, VisionProvider
from .providers.gemini import GeminiProvider
from .uploads import read_body, read_first_file

logger = logging.getLogger("snap_action")

MAX_ANSWER_BYTES = 10_000


class Answer(BaseModel):
    clarification_id: str = Field(min_length=1, max_length=64)
    answer: str = Field(min_length=1, max_length=500)


def _configure_logging() -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def _gemini_providers(settings: Settings) -> list[VisionProvider]:
    """The main model, then the backup if there is one."""
    models = [settings.model]
    if settings.backup_model and settings.backup_model != settings.model:
        models.append(settings.backup_model)
    return [
        GeminiProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=model,
            thinking_level=settings.thinking_level,
            timeout_seconds=settings.model_timeout_seconds,
            # With a backup available, switch instead of retrying the same model.
            attempts=1 if len(models) > 1 else 2,
        )
        for model in models
    ]


@contextmanager
def _tracked(endpoint: str) -> Iterator[tuple[str, AgentStats]]:
    """Log one line per request, and turn model failures into HTTP errors."""
    request_id = uuid.uuid4().hex[:8]
    stats = AgentStats()
    started = time.perf_counter()
    status = "error"
    try:
        try:
            yield request_id, stats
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
        status = "ok"
    except HTTPException as exc:
        status = str(exc.status_code)
        raise
    finally:
        if stats.validation_errors:
            logger.warning(
                "request=%s invalid_fields=%s", request_id, stats.validation_errors
            )
        logger.info(
            "request=%s endpoint=%s status=%s model=%s fallback=%s total_ms=%d "
            "steps=%d input_tokens=%d output_tokens=%d thought_tokens=%d "
            "total_tokens=%d",
            request_id,
            endpoint,
            status,
            stats.model,
            stats.fallback_used,
            round((time.perf_counter() - started) * 1000),
            stats.steps,
            stats.usage.input_tokens,
            stats.usage.output_tokens,
            stats.usage.thought_tokens,
            stats.usage.total_tokens,
        )


def create_app(
    settings: Settings | None = None,
    providers: list[VisionProvider] | None = None,
) -> FastAPI:
    """Build the app. Tests pass in their own settings and fake providers."""
    _configure_logging()
    settings = settings or Settings()
    providers = providers or _gemini_providers(settings)
    zone = ZoneInfo(settings.timezone)  # fails at startup if misspelled
    expected_token = settings.api_token.get_secret_value().encode()
    questions = PendingStore(settings.clarification_ttl_seconds)

    app = FastAPI(title="Snap Action", docs_url=None, redoc_url=None, openapi_url=None)

    def require_token(x_auth_token: str = Header(default="")) -> None:
        # compare_digest takes the same time however wrong the guess is.
        if not secrets.compare_digest(x_auth_token.encode(), expected_token):
            raise HTTPException(401, "Missing or invalid X-Auth-Token header")

    def limits(stats: AgentStats) -> dict:
        return dict(
            now=datetime.now(zone),
            zone=zone,
            max_steps=settings.max_agent_steps,
            max_actions=settings.max_actions,
            stats=stats,
        )

    def respond(
        request_id: str,
        result: AgentResult,
        previous: Pending | None = None,
        answer: str | None = None,
    ) -> dict:
        actions = []
        for action in result.actions:
            key = ""
            if isinstance(action, Clarification):
                pending = next_pending(action, previous, answer)
                if isinstance(pending, Pending):
                    key = questions.add(pending)
                else:
                    action = pending  # gave up asking
            actions.append(to_phone(action, key))

        notices = []
        if result.rejected_calls:
            notices.append("Some suggestions were invalid and were left out.")
        if result.step_limit_reached:
            notices.append("A limit was reached, so the list may be incomplete.")
        return {
            "request_id": request_id,
            "notice": " ".join(notices),
            "actions": actions,
        }

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    # The dependency runs before the body is read, so strangers upload nothing.
    @app.post("/analyze", dependencies=[Depends(require_token)])
    async def analyze(request: Request) -> dict:
        with _tracked("analyze") as (request_id, stats):
            upload = await read_first_file(request, settings.max_upload_bytes)
            try:
                image = await run_in_threadpool(prepare_image, upload)
            except BadImageError as exc:
                raise HTTPException(415, str(exc)) from exc

            context = limits(stats)
            task = Task(
                prompt=build_prompt(context["now"], zone.key), image_jpeg=image
            )
            result = await run_in_threadpool(
                run_with_fallback, providers, task, **context
            )
            return respond(request_id, result)

    @app.post("/clarify", dependencies=[Depends(require_token)])
    async def clarify(request: Request) -> dict:
        with _tracked("clarify") as (request_id, stats):
            body = await read_body(request, MAX_ANSWER_BYTES)
            try:
                reply = Answer.model_validate_json(body)
            except ValidationError as exc:
                raise HTTPException(
                    422, "Send JSON with clarification_id and a short answer"
                ) from exc

            pending = questions.take(reply.clarification_id)
            if pending is None:
                raise HTTPException(
                    404, "That question expired. Share the image again."
                )
            try:
                result = await run_in_threadpool(
                    answer_question,
                    pending,
                    reply.answer,
                    providers,
                    **limits(stats),
                )
            except Exception:
                questions.restore(reply.clarification_id, pending)
                raise
            return respond(request_id, result, pending, reply.answer)

    return app
