"""The four tools the model may call, and validation for their arguments.

None of these tools does anything by itself. Each call is only a proposal that
the server checks and the user later confirms on the phone.

The grounding checks compare each value with the text the model quoted for it.
They catch inconsistent answers. They cannot prove the quote is really in the
image, so the user's confirmation still matters.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .providers.base import ToolSpec

Weekday = Literal[
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
EMAIL_PATTERN = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


def _numbers(text: str) -> set[int]:
    return {int(match) for match in re.findall(r"\d+", text)}


class Strict(BaseModel):
    # Unknown arguments are an error, not silently ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DateFact(Strict):
    text: str = Field(
        min_length=1,
        description="Exact characters showing the date, including the year if printed",
    )
    month: int | None = Field(ge=1, le=12, description="null for relative dates")
    day: int | None = Field(ge=1, le=31, description="null for relative dates")
    year: int | None = Field(ge=1900, le=2200, description="Only if printed")
    weekday: Weekday | None = Field(description="Only if printed")

    @model_validator(mode="after")
    def grounded_in_text(self) -> "DateFact":
        numbers = _numbers(self.text)
        lowered = self.text.lower()
        if self.day is not None and self.day not in numbers:
            raise ValueError("day does not appear in date.text; do not infer dates")
        if self.month is not None:
            if MONTHS[self.month - 1] not in lowered and self.month not in numbers:
                raise ValueError("month does not appear in date.text")
        if self.year is not None and not {self.year, self.year % 100} & numbers:
            raise ValueError(
                "year does not appear in date.text; use null if it is not printed"
            )
        return self


class TimeFact(Strict):
    text: str = Field(min_length=1, description="Exact characters showing the time")
    hour: int = Field(ge=0, le=23, description="24-hour clock")
    minute: int = Field(ge=0, le=59)

    @model_validator(mode="after")
    def grounded_in_text(self) -> "TimeFact":
        lowered = self.text.lower()
        if self.minute == 0:
            if self.hour == 12 and ("noon" in lowered or "midday" in lowered):
                return self
            if self.hour == 0 and "midnight" in lowered:
                return self

        numbers = _numbers(self.text)
        twelve_hour = self.hour % 12 or 12
        compact = {self.hour * 100 + self.minute, twelve_hour * 100 + self.minute}
        has_compact = bool(compact & numbers)  # "1630" style
        if not ({self.hour, twelve_hour} & numbers or has_compact):
            raise ValueError("hour does not appear in the time text; do not infer times")
        if self.minute and not (self.minute in numbers or has_compact):
            raise ValueError("minute does not appear in the time text")

        # Check AM/PM only for a single time; ranges like "11-2 PM" are mixed.
        if not re.search(r"[-–—]|\bto\b", lowered):
            am = bool(re.search(r"(?<![a-z])a\.?m\.?(?![a-z])", lowered))
            pm = bool(re.search(r"(?<![a-z])p\.?m\.?(?![a-z])", lowered))
            if (pm and not am and self.hour < 12) or (am and not pm and self.hour >= 12):
                raise ValueError("hour contradicts AM/PM in the time text")
        return self


class ProposeCalendarEvent(Strict):
    title: str = Field(min_length=1, max_length=200)
    date: DateFact | None
    start_time: TimeFact | None
    end_time: TimeFact | None
    location: str | None = Field(max_length=300)
    notes: str | None = Field(max_length=1000)


class ProposeEmailDraft(Strict):
    recipient_address: str | None = Field(
        description="One address printed in the image, or null if none is printed"
    )
    recipient_evidence: str | None = Field(
        description="Exact image text containing the address"
    )
    recipient_name: str | None = Field(max_length=200)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def recipient_is_grounded(self) -> "ProposeEmailDraft":
        address = self.recipient_address
        if address is None:
            return self
        if not EMAIL_PATTERN.fullmatch(address):
            raise ValueError("recipient_address must be exactly one email address")
        if address.lower() not in (self.recipient_evidence or "").lower():
            raise ValueError(
                "recipient_evidence must quote the address; never invent recipients"
            )
        return self


class AskClarification(Strict):
    question: str = Field(min_length=1, max_length=500)
    about: Literal["calendar_event", "email_draft", "other"]
    known_details: str = Field(
        max_length=1000, description="Facts already read that the answer will complete"
    )


class NoAction(Strict):
    reason: str = Field(min_length=1, max_length=500)


TOOLS: dict[str, tuple[type[Strict], str]] = {
    "propose_calendar_event": (
        ProposeCalendarEvent,
        "Propose one calendar event. Call once per distinct event. Pass null for "
        "any date or time the image does not show; the user will be asked.",
    ),
    "propose_email_draft": (
        ProposeEmailDraft,
        "Propose an email when the image asks the reader to send one, such as an "
        "RSVP or application. Pass a null address if none is printed.",
    ),
    "ask_clarification": (
        AskClarification,
        "Ask the user one question when the image is ambiguous or unreadable in a "
        "way the other tools cannot express.",
    ),
    "no_action": (
        NoAction,
        "Use only when the image calls for no calendar event and no email.",
    ),
}

TOOL_SPECS = [
    ToolSpec(name, description, model.model_json_schema())
    for name, (model, description) in TOOLS.items()
]
