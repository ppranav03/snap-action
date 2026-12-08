"""Answering clarifications, falling back to the backup model, and phone output."""

import json

import pytest

from helpers import FakeProvider, call, date_fact, email_args, event_args, time_fact
from snap_action.followup import Pending, PendingStore
from snap_action.providers.base import ProviderError
from test_analyze import AUTH, make_client, post

MISMATCH = event_args(date=date_fact("FRI AUG 30TH", 8, 30, None, "Friday"))
FIXED = event_args(date=date_fact("September 3", 9, 3))
NO_TIME = event_args(start_time=None)
NO_RECIPIENT = email_args(recipient_address=None, recipient_evidence=None)


def ask(provider, **overrides):
    """Run /analyze and return the client and the first action."""
    client = make_client(provider, **overrides)
    return client, post(client).json()["actions"][0]


def answer(client, action, text, headers=AUTH):
    return client.post(
        "/clarify",
        json={"clarification_id": action["clarification_id"], "answer": text},
        headers=headers,
    )


def asking(first_call_arguments, *later_turns, name="propose_calendar_event"):
    first = [call(name, first_call_arguments)]
    return FakeProvider([first, [], *later_turns])


def test_clarification_shape_hides_internal_details():
    _, action = ask(asking(NO_TIME))
    assert action["type"] == "clarification"
    assert action["clarification_id"]
    assert action["display"] == action["question"]
    assert "known_details" not in action
    assert "source" not in action


def test_calendar_event_has_display_and_no_nulls():
    _, action = ask(FakeProvider([[call(arguments=event_args(location=None))], []]))
    assert action["location"] == "" and action["notes"] == ""
    assert action["start"] == "2027-03-05T14:00:00-05:00"
    assert "Starts: Fri, Mar 5, 2027, 2:00 PM" in action["display"]
    assert "Note: End time assumed" in action["display"]


def test_answer_completes_the_event_without_the_image():
    provider = asking(MISMATCH, [call(arguments=FIXED)], [])
    client, question = ask(provider)
    response = answer(client, question, "September 3")
    assert response.status_code == 200
    event = response.json()["actions"][0]
    assert event["type"] == "calendar_event"
    assert event["start"].startswith("2027-09-03T14:00")

    followup = provider.sessions[1]
    assert followup["image_jpeg"] is None
    assert "September 3" in followup["prompt"]
    names = [tool.name for tool in followup["tools"]]
    assert "propose_email_draft" not in names


@pytest.mark.parametrize(
    "proposal",
    [
        # A date the user never typed.
        event_args(date=date_fact("September 10", 9, 10)),
        # A changed time the user never typed.
        FIXED | {"start_time": time_fact("5 PM", 17)},
    ],
)
def test_followup_rejects_values_the_user_did_not_give(proposal):
    provider = asking(MISMATCH, [call(arguments=proposal)], [call(arguments=FIXED)], [])
    client, question = ask(provider)
    event = answer(client, question, "September 3").json()["actions"][0]
    assert event["start"].startswith("2027-09-03T14:00")
    assert provider.sent[3][0][0].is_error  # the first follow-up call was refused


def test_values_the_model_adds_on_its_own_are_stripped():
    # Seen from the real models: an extra year, weekday and end time.
    embellished = event_args(
        date=date_fact("September 3", 9, 3, 2026, "Thursday"),
        end_time=time_fact("9 PM", 21),
    )
    provider = asking(MISMATCH, [call(arguments=embellished)], [])
    client, question = ask(provider)
    event = answer(client, question, "September 3").json()["actions"][0]
    assert event["start"] == "2027-09-03T14:00:00-04:00"
    assert event["end"] == "2027-09-03T15:00:00-04:00"
    assert len(event["assumptions"]) == 2
    assert not provider.sent[3][0][0].is_error


def test_year_and_weekday_the_user_typed_are_kept():
    typed = event_args(
        date=date_fact("Friday September 3, 2027", 9, 3, 2027, "Friday")
    )
    provider = asking(MISMATCH, [call(arguments=typed)], [])
    client, question = ask(provider)
    reply = answer(client, question, "Friday September 3, 2027")
    event = reply.json()["actions"][0]
    assert event["start"].startswith("2027-09-03")
    assert not any("Year" in note for note in event["assumptions"])


def test_known_facts_are_kept_if_the_model_drops_them():
    start = {"date": None, "start_time": time_fact()}
    dropped = event_args(date=date_fact("April 2", 4, 2), start_time=None)
    provider = asking(event_args(**start), [call(arguments=dropped)], [])
    client, question = ask(provider)
    event = answer(client, question, "April 2").json()["actions"][0]
    assert event["start"] == "2027-04-02T14:00:00-04:00"


def test_two_questions_in_a_row_remember_the_first_answer():
    with_date = event_args(date=date_fact("April 2", 4, 2), start_time=None)
    complete = with_date | {"start_time": time_fact("6 PM", 18)}
    provider = asking(
        event_args(date=None, start_time=None),
        [call(arguments=with_date)],
        [],
        [call(arguments=complete)],
        [],
    )
    client, first = ask(provider)
    second = answer(client, first, "April 2").json()["actions"][0]
    assert second["type"] == "clarification"
    assert second["clarification_id"] != first["clarification_id"]
    event = answer(client, second, "6 PM").json()["actions"][0]
    assert event["start"] == "2027-04-02T18:00:00-04:00"


def test_gives_up_after_too_many_rounds():
    unclear = [call(arguments=NO_TIME)]
    provider = asking(NO_TIME, unclear, [], unclear, [], unclear, [])
    client, action = ask(provider)
    for _ in range(3):
        action = answer(client, action, "not sure").json()["actions"][0]
    assert action["type"] == "no_action"


def test_missing_recipient_is_filled_without_a_model_call():
    provider = asking(NO_RECIPIENT, name="propose_email_draft")
    client, question = ask(provider)
    calls_before = len(provider.sent)

    again = answer(client, question, "no idea").json()["actions"][0]
    assert again["type"] == "clarification"
    draft = answer(client, again, "Use sam@example.com.").json()["actions"][0]
    assert draft["type"] == "email_draft"
    assert draft["to"] == "sam@example.com"
    assert draft["body"] == "I will attend."
    assert len(provider.sent) == calls_before


def test_each_question_can_be_answered_once():
    client, question = ask(asking(NO_RECIPIENT, name="propose_email_draft"))
    assert answer(client, question, "sam@example.com").status_code == 200
    assert answer(client, question, "sam@example.com").status_code == 404


def test_question_survives_a_model_failure():
    provider = asking(NO_TIME)
    client, question = ask(provider)
    provider.error = ProviderError("down", 503)
    assert answer(client, question, "6 PM").status_code == 503
    provider.error = None
    complete = [call(arguments=event_args(start_time=time_fact("6 PM", 18)))]
    provider.turns = [complete, []]
    assert answer(client, question, "6 PM").status_code == 200


def test_clarify_requires_token_and_valid_small_body():
    client, question = ask(asking(NO_TIME))
    assert answer(client, question, "6 PM", headers={}).status_code == 401
    assert client.post("/clarify", content=b"{}", headers=AUTH).status_code == 422
    assert answer(client, question, "x" * 501).status_code == 422
    assert answer(client, question, "x" * 20_000).status_code == 413


def test_store_expires_and_stays_bounded():
    now = [0.0]
    store = PendingStore(ttl_seconds=10, max_items=2, clock=lambda: now[0])
    pending = Pending(question=None)
    first, second, third = (store.add(pending) for _ in range(3))
    assert store.take(first) is None  # pushed out by newer ones
    assert store.take(second) is pending
    now[0] = 11
    assert store.take(third) is None


@pytest.mark.parametrize("status", [None, 429, 500, 503])
def test_backup_model_covers_temporary_failures(status):
    main = FakeProvider(error=ProviderError("down", status))
    backup = FakeProvider()
    response = post(make_client(main, backup=backup))
    assert response.status_code == 200
    assert len(backup.sessions) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_setup_errors_do_not_use_the_backup(status):
    main = FakeProvider(error=ProviderError("bad setup", status))
    backup = FakeProvider()
    assert post(make_client(main, backup=backup)).status_code == 502
    assert backup.sessions == []


def test_both_models_failing():
    down = ProviderError("down", 503)
    client = make_client(FakeProvider(error=down), backup=FakeProvider(error=down))
    response = post(client)
    assert response.status_code == 503
    assert "detail" in json.loads(response.text)
