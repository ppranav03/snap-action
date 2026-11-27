"""A scripted fake model, so tests are free, offline and repeatable."""

from snap_action.providers.base import ModelTurn, ToolCall, Usage


def date_fact(text="March 5", month=3, day=5, year=None, weekday=None):
    return dict(text=text, month=month, day=day, year=year, weekday=weekday)


def time_fact(text="2 PM", hour=14, minute=0):
    return dict(text=text, hour=hour, minute=minute)


def event_args(**changes):
    args = dict(
        title="Bake Sale",
        date=date_fact(),
        start_time=time_fact(),
        end_time=None,
        location="Library",
        notes=None,
    )
    return args | changes


def email_args(**changes):
    args = dict(
        recipient_address="rsvp@example.com",
        recipient_evidence="RSVP: rsvp@example.com",
        recipient_name=None,
        subject="RSVP",
        body="I will attend.",
    )
    return args | changes


def call(name="propose_calendar_event", arguments=None, call_id="c1"):
    return ToolCall(call_id, name, event_args() if arguments is None else arguments)


class FakeProvider:
    """Replays `turns`, a list where each item is the tool calls for one turn."""

    model = "fake-model"

    def __init__(self, turns=None, error=None):
        self.turns = [[call()], []] if turns is None else list(turns)
        self.error = error
        self.sessions = []
        self.sent = []

    def start_session(self, **kwargs):
        self.sessions.append(kwargs)
        return self

    def send(self, results, feedback=None):
        self.sent.append((results, feedback))
        if self.error:
            raise self.error
        calls = self.turns.pop(0) if self.turns else []
        return ModelTurn(calls, Usage(100, 20, 5, 125))
