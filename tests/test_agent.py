"""The agent loop: retries, step cap, duplicates."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from helpers import FakeProvider, call, email_args, event_args
from snap_action.agent import AgentError, AgentStats, Task, run_agent

ZONE = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZONE)
BAD = call(arguments=event_args(title=""), call_id="bad")
GOOD = call()
EMAIL = call("propose_email_draft", email_args(), "c2")
NOTHING = call("no_action", {"reason": "A cat photo."}, "c3")


def run(turns, **limits):
    provider = FakeProvider(turns)
    stats = AgentStats()
    options = {"max_steps": 4, "max_actions": 10} | limits
    task = Task(prompt="p", image_jpeg=b"jpg")
    result = run_agent(provider, task, now=NOW, zone=ZONE, stats=stats, **options)
    return result, provider, stats


def types(result):
    return [action.type for action in result.actions]


def many_events(count):
    return [call(arguments=event_args(title=f"Event {i}")) for i in range(count)]


def test_several_actions_from_one_image():
    result, provider, stats = run([[GOOD, EMAIL], []])
    assert types(result) == ["calendar_event", "email_draft"]
    assert stats.steps == 2
    results = provider.sent[1][0]
    assert [(r.call_id, r.is_error) for r in results] == [("c1", False), ("c2", False)]


def test_invalid_call_is_retried_once_then_succeeds():
    result, provider, stats = run([[BAD], [GOOD], []])
    assert types(result) == ["calendar_event"]
    assert result.rejected_calls == 0
    error = provider.sent[1][0][0]
    assert error.is_error and "title" in error.content
    assert stats.validation_errors == ["propose_calendar_event.title"]


def test_second_invalid_output_stops_and_keeps_valid_actions():
    result, provider, _ = run([[GOOD, BAD], [BAD], [EMAIL]])
    assert types(result) == ["calendar_event"]
    assert result.rejected_calls == 1
    assert len(provider.sent) == 2


def test_model_giving_up_after_an_error_is_reported():
    result, _, _ = run([[GOOD, BAD], []])
    assert result.rejected_calls == 1


def test_only_invalid_output_raises():
    with pytest.raises(AgentError):
        run([[BAD], [BAD]])


def test_unknown_tool_is_rejected():
    result, provider, _ = run([[call("send_email", {})], [GOOD], []])
    assert types(result) == ["calendar_event"]
    assert provider.sent[1][0][0].is_error


def test_reply_without_tool_call_is_nudged_once():
    result, provider, _ = run([[], [GOOD], []])
    assert types(result) == ["calendar_event"]
    assert "tool" in provider.sent[1][1]
    with pytest.raises(AgentError):
        run([[], [], [GOOD]])


def test_step_cap():
    turns = [[event] for event in many_events(20)]
    result, provider, _ = run(turns, max_steps=3)
    assert len(provider.sent) == 3
    assert len(result.actions) == 3
    assert result.step_limit_reached


def test_action_cap():
    result, _, _ = run([many_events(5), []], max_actions=2)
    assert len(result.actions) == 2
    assert result.step_limit_reached


def test_repeated_calls_are_not_duplicated():
    result, _, _ = run([[GOOD], [GOOD], []])
    assert len(result.actions) == 1


def test_no_action_alone_and_alongside_real_actions():
    assert types(run([[NOTHING], []])[0]) == ["no_action"]
    assert types(run([[NOTHING, GOOD], []])[0]) == ["calendar_event"]
