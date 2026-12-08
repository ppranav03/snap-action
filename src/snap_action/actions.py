"""Turn validated tool calls into the actions the phone will show.

All guessing happens here, in plain code, so every assumption is predictable and
labeled. The model only reports what the image shows.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from .tools import (
    AskClarification,
    DateFact,
    NoAction,
    ProposeCalendarEvent,
    ProposeEmailDraft,
    Strict,
)

DEFAULT_DURATION = timedelta(hours=1)
DATE_HINT = 'Reply with a full date, like "March 5".'


class CalendarEvent(BaseModel):
    type: Literal["calendar_event"] = "calendar_event"
    title: str
    start: datetime
    end: datetime
    timezone: str
    location: str | None
    notes: str | None
    assumptions: list[str]
    warnings: list[str]


class EmailDraft(BaseModel):
    type: Literal["email_draft"] = "email_draft"
    to: str
    recipient_name: str | None
    subject: str
    body: str


class Clarification(BaseModel):
    type: Literal["clarification"] = "clarification"
    question: str
    about: Literal["calendar_event", "email_draft", "other"]
    known_details: str
    # The incomplete proposal, kept on the server so the answer can finish it.
    source: ProposeCalendarEvent | ProposeEmailDraft | None = Field(
        default=None, exclude=True, repr=False
    )


class Nothing(BaseModel):
    type: Literal["no_action"] = "no_action"
    reason: str


Action = CalendarEvent | EmailDraft | Clarification | Nothing


def to_action(call: Strict, now: datetime, zone: ZoneInfo) -> Action:
    match call:
        case ProposeCalendarEvent():
            return _calendar_action(call, now, zone)
        case ProposeEmailDraft():
            return _email_action(call)
        case AskClarification():
            return Clarification(**call.model_dump())
        case NoAction():
            return Nothing(reason=call.reason)
    raise TypeError(f"Unknown tool call: {type(call).__name__}")


def _email_action(call: ProposeEmailDraft) -> Action:
    if call.recipient_address is None:
        who = call.recipient_name or "the recipient"
        return Clarification(
            question=f"What is the email address for {who}?",
            about="email_draft",
            known_details=f"Subject: {call.subject}\nBody: {call.body}",
            source=call,
        )
    return EmailDraft(
        to=call.recipient_address,
        recipient_name=call.recipient_name,
        subject=call.subject,
        body=call.body,
    )


def _next_upcoming(month: int, day: int, today: date) -> date | None:
    """The first month/day on or after today. Looks ahead for February 29."""
    for year in range(today.year, today.year + 9):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= today:
            return candidate
    return None


def _describe(day: date) -> str:
    return f"{day:%A, %B} {day.day}, {day.year}"


def _resolve_date(fact: DateFact, today: date) -> tuple[date | None, str | None]:
    """Return (date, None), or (None, question to ask)."""
    if fact.month is None or fact.day is None:
        return None, f'The image says "{fact.text}". What date is that? {DATE_HINT}'

    if fact.year is None:
        resolved = _next_upcoming(fact.month, fact.day, today)
    else:
        try:
            resolved = date(fact.year, fact.month, fact.day)
        except ValueError:
            resolved = None
    if resolved is None:
        return None, f'"{fact.text}" is not a valid date. What is it? {DATE_HINT}'

    if fact.weekday and f"{resolved:%A}" != fact.weekday:
        return None, (
            f'The image says "{fact.text}" ({fact.weekday}), but '
            f"{_describe(resolved)} does not match that weekday. "
            f"What is the correct date? {DATE_HINT}"
        )
    return resolved, None


def _calendar_action(
    call: ProposeCalendarEvent, now: datetime, zone: ZoneInfo
) -> Action:
    def ask(question: str) -> Clarification:
        return Clarification(
            question=f"{call.title}: {question}",
            about="calendar_event",
            known_details=call.model_dump_json(exclude_none=True),
            source=call,
        )

    if call.date is None:
        return ask(f"What date is this event? {DATE_HINT}")
    day, question = _resolve_date(call.date, now.date())
    if day is None:
        return ask(question or f"What date is this event? {DATE_HINT}")
    if call.start_time is None:
        return ask(
            f'What time does it start on {_describe(day)}? Reply like "6:30 PM".'
        )

    assumptions: list[str] = []
    warnings: list[str] = []
    if call.date.year is None:
        assumptions.append(f"Year {day.year} assumed: no year is shown")

    def at(on: date, hour: int, minute: int) -> datetime:
        return datetime(on.year, on.month, on.day, hour, minute, tzinfo=zone)

    start = at(day, call.start_time.hour, call.start_time.minute)
    if call.end_time is None:
        # Add in UTC so a daylight-saving change still gives one real hour.
        end = (start.astimezone(UTC) + DEFAULT_DURATION).astimezone(zone)
        assumptions.append("End time assumed: 1 hour after the start")
    else:
        end = at(day, call.end_time.hour, call.end_time.minute)
        if end == start:
            return ask("The start and end times are the same. When does it end?")
        if end < start:
            end = at(day + timedelta(days=1), call.end_time.hour, call.end_time.minute)
            assumptions.append("Assumed the event ends the next day")

    if start < now:
        warnings.append("This event starts in the past")

    return CalendarEvent(
        title=call.title,
        start=start,
        end=end,
        timezone=zone.key,
        location=call.location,
        notes=call.notes,
        assumptions=assumptions,
        warnings=warnings,
    )
