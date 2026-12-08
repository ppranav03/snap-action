"""The JSON the iPhone Shortcut reads.

Shortcuts handles missing values badly and formatting text there is tedious, so
every field is always present (empty string rather than null) and each action
carries a ready-to-show `display` text.
"""

from datetime import datetime

from .actions import Action, CalendarEvent, Clarification, EmailDraft, Nothing


def _when(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (
        f"{moment:%a, %b} {moment.day}, {moment.year}, "
        f"{hour}:{moment.minute:02d} {half}"
    )


def display_text(action: Action) -> str:
    match action:
        case CalendarEvent():
            lines = [
                action.title,
                f"Starts: {_when(action.start)}",
                f"Ends: {_when(action.end)}",
            ]
            if action.location:
                lines.append(f"Where: {action.location}")
            lines += [f"WARNING: {warning}" for warning in action.warnings]
            lines += [f"Note: {assumption}" for assumption in action.assumptions]
            return "\n".join(lines)
        case EmailDraft():
            return f"To: {action.to}\nSubject: {action.subject}\n\n{action.body}"
        case Clarification():
            return action.question
        case Nothing():
            return action.reason
    raise TypeError(f"Unknown action: {type(action).__name__}")


def to_phone(action: Action, clarification_id: str = "") -> dict:
    # known_details stays on the server; the phone only needs the question's id.
    data = action.model_dump(mode="json", exclude={"known_details"})
    data = {key: "" if value is None else value for key, value in data.items()}
    if isinstance(action, Clarification):
        data["clarification_id"] = clarification_id
    data["display"] = display_text(action)
    return data
