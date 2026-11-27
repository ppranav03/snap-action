"""Argument validation and the rules for missing information."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from helpers import date_fact, email_args, event_args, time_fact
from snap_action.actions import to_action
from snap_action.tools import (
    DateFact,
    ProposeCalendarEvent,
    ProposeEmailDraft,
    TimeFact,
)

ZONE = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=ZONE)  # a Friday


def event(**changes):
    return to_action(ProposeCalendarEvent(**event_args(**changes)), NOW, ZONE)


def test_missing_year_and_end_time_are_assumed_and_labeled():
    action = event()
    assert action.start.isoformat() == "2027-03-05T14:00:00-05:00"
    assert action.end - action.start == timedelta(hours=1)
    assert len(action.assumptions) == 2
    assert action.warnings == []


def test_nothing_assumed_when_everything_is_printed():
    action = event(
        date=date_fact("December 5, 2026", 12, 5, 2026, "Saturday"),
        end_time=time_fact("4 PM", 16),
    )
    assert action.start.year == 2026
    assert action.end.hour == 16
    assert action.assumptions == []


def test_today_counts_as_upcoming():
    action = event(date=date_fact("Nov 27", 11, 27), start_time=time_fact("8 PM", 20))
    assert action.start.year == 2026


def test_leap_day_without_year_finds_next_leap_year():
    assert event(date=date_fact("Feb 29", 2, 29)).start.year == 2028


@pytest.mark.parametrize(
    "changes",
    [
        {"date": None},
        {"start_time": None},
        {"date": date_fact("next Friday", None, None)},
        {"date": date_fact("Feb 30", 2, 30)},
        # The real flyer case: Aug 30, 2027 is a Monday.
        {"date": date_fact("FRI AUG 30TH", 8, 30, None, "Friday")},
        {"date": date_fact("Sunday Dec 5, 2026", 12, 5, 2026, "Sunday")},
        {"end_time": time_fact("2 PM", 14)},
    ],
)
def test_missing_or_conflicting_information_asks(changes):
    action = event(**changes)
    assert action.type == "clarification"
    assert action.about == "calendar_event"
    assert "Bake Sale" in action.question


def test_overnight_event_ends_next_day():
    action = event(start_time=time_fact("9 PM", 21), end_time=time_fact("1 AM", 1))
    assert action.end - action.start == timedelta(hours=4)
    assert any("next day" in a for a in action.assumptions)


def test_printed_past_date_is_flagged():
    action = event(date=date_fact("March 5, 2026", 3, 5, 2026))
    assert action.warnings


def test_default_hour_is_real_time_across_daylight_saving():
    # Clocks jump from 2 AM to 3 AM on March 14, 2027.
    action = event(
        date=date_fact("March 14", 3, 14), start_time=time_fact("1:30 AM", 1, 30)
    )
    assert action.end.timestamp() - action.start.timestamp() == 3600


@pytest.mark.parametrize(
    "fields",
    [
        date_fact("March 5", 3, 6),  # wrong day
        date_fact("March 5", 4, 5),  # wrong month
        date_fact("March 5", 3, 5, 2027),  # invented year
        date_fact("next week", 3, 5),  # invented date
    ],
)
def test_ungrounded_dates_are_rejected(fields):
    with pytest.raises(ValidationError):
        DateFact(**fields)


@pytest.mark.parametrize("text", ["3/5/27", "2027-03-05", "Mar 5th 2027"])
def test_date_formats_accepted(text):
    DateFact(**date_fact(text, 3, 5, 2027))


@pytest.mark.parametrize(
    "text, hour, minute",
    [
        ("4-7 PM", 16, 0),
        ("11-2 PM", 11, 0),
        ("noon", 12, 0),
        ("Midnight", 0, 0),
        ("6:30pm", 18, 30),
        ("1630", 16, 30),
        ("12 a.m.", 0, 0),
        ("9", 9, 0),
    ],
)
def test_time_formats_accepted(text, hour, minute):
    TimeFact(**time_fact(text, hour, minute))


@pytest.mark.parametrize(
    "text, hour, minute",
    [
        ("evening", 18, 0),  # invented time
        ("2 PM", 15, 0),  # wrong hour
        ("2 PM", 14, 30),  # invented minutes
        ("2 PM", 2, 0),  # wrong half of the day
        ("9 AM", 21, 0),
    ],
)
def test_ungrounded_times_are_rejected(text, hour, minute):
    with pytest.raises(ValidationError):
        TimeFact(**time_fact(text, hour, minute))


def test_grounded_email():
    action = to_action(ProposeEmailDraft(**email_args()), NOW, ZONE)
    assert action.type == "email_draft"
    assert action.to == "rsvp@example.com"


def test_missing_recipient_asks():
    arguments = email_args(recipient_address=None, recipient_evidence=None)
    action = to_action(ProposeEmailDraft(**arguments), NOW, ZONE)
    assert action.type == "clarification"
    assert action.about == "email_draft"


@pytest.mark.parametrize(
    "changes",
    [
        {"recipient_evidence": "Email the organizer"},
        {"recipient_evidence": None},
        {"recipient_address": "not-an-address"},
        {
            "recipient_address": "a@x.com,b@y.com",
            "recipient_evidence": "a@x.com,b@y.com",
        },
    ],
)
def test_ungrounded_recipients_are_rejected(changes):
    with pytest.raises(ValidationError):
        ProposeEmailDraft(**email_args(**changes))


def test_unknown_arguments_are_rejected():
    with pytest.raises(ValidationError):
        ProposeCalendarEvent(**event_args(), send_now=True)
