"""Checks what the Gemini provider sends and how it reads the reply."""

from types import SimpleNamespace

import pytest

from snap_action.providers.base import ProviderError, ToolResult, ToolSpec, Usage
from snap_action.providers.gemini import GeminiProvider


def start(create):
    client = SimpleNamespace(interactions=SimpleNamespace(create=create))
    provider = GeminiProvider(
        api_key="unused",
        model="m",
        thinking_level="low",
        timeout_seconds=1,
        client=client,
    )
    return provider.start_session(
        image_jpeg=b"jpg",
        system_instruction="s",
        prompt="p",
        tools=[ToolSpec("t", "d", {"type": "object"})],
    )


def step(**fields):
    return SimpleNamespace(model_dump=lambda **_: fields, **fields)


def test_resends_full_history_without_storing():
    sent = []
    model_steps = [
        step(type="thought", signature="sig"),
        step(type="function_call", id="c1", name="t", arguments={"a": 1}),
    ]

    def create(**kwargs):
        sent.append(kwargs)
        usage = SimpleNamespace(
            total_input_tokens=10,
            total_output_tokens=4,
            total_thought_tokens=None,
            total_tokens=14,
        )
        steps = model_steps if len(sent) == 1 else []
        return SimpleNamespace(status="requires_action", steps=steps, usage=usage)

    session = start(create)
    turn = session.send([])
    assert [(c.id, c.name, c.arguments) for c in turn.calls] == [("c1", "t", {"a": 1})]
    assert turn.usage == Usage(10, 4, 0, 14)
    session.send([ToolResult("c1", "t", "ok")])

    assert all(request["store"] is False for request in sent)
    assert sent[0]["input"][0]["content"][1]["data"] == "anBn"  # base64 of b"jpg"
    assert [s["type"] for s in sent[1]["input"]] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
    ]
    assert sent[1]["input"][1]["signature"] == "sig"
    assert sent[1]["input"][3]["call_id"] == "c1"
    assert sent[1]["tools"] == sent[0]["tools"]


def test_wraps_sdk_errors_with_status_code():
    class RateLimited(Exception):
        status_code = 429

    def create(**kwargs):
        raise RateLimited("slow down")

    with pytest.raises(ProviderError) as caught:
        start(create).send([])
    assert caught.value.status_code == 429


def test_incomplete_response_is_an_error():
    def create(**kwargs):
        return SimpleNamespace(status="incomplete", steps=[], usage=None)

    with pytest.raises(ProviderError):
        start(create).send([])
