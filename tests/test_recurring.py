"""Repeating events: what a rule must say, and what a series id may reach."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gcal import READ_SCOPE, WRITE_SCOPE, CalendarAccount, _rrule  # noqa: E402

WRITABLE = "me@example.com"
RULE = ["RRULE:FREQ=DAILY;COUNT=30"]


def account(stored_event: dict):
    """A writable account whose Google answers with one stored event."""
    calendars = CalendarAccount("someone", WRITABLE)
    calendars._creds = MagicMock(scopes=[READ_SCOPE, WRITE_SCOPE])
    api = MagicMock()
    api.calendarList().list().execute.return_value = {
        "items": [{"id": WRITABLE, "timeZone": "Europe/Berlin"}]
    }
    api.events().get().execute.return_value = stored_event
    api.events().patch().execute.return_value = {"id": stored_event["id"], **stored_event}
    calendars._api = api
    return calendars, api


def test_a_rule_is_written_the_way_google_stores_it():
    assert _rrule("freq=weekly;byday=mo,th;count=10") == "RRULE:FREQ=WEEKLY;BYDAY=MO,TH;COUNT=10"
    assert _rrule("RRULE:FREQ=DAILY;UNTIL=20261220") == "RRULE:FREQ=DAILY;UNTIL=20261220"


def test_a_series_without_an_end_is_refused():
    with pytest.raises(ValueError, match="needs an end"):
        _rrule("FREQ=DAILY")


def test_something_that_is_not_a_rule_is_refused():
    with pytest.raises(ValueError, match="not a repeat rule"):
        _rrule("every monday")


def test_create_sends_the_rule():
    calendars, api = account({"id": "x"})
    api.events().insert().execute.return_value = {"id": "series1", "recurrence": RULE}

    created = calendars.create_event("Lernen", "2026-11-16T08:00", repeat="FREQ=DAILY;COUNT=30")

    body = api.events().insert.call_args.kwargs["body"]
    assert body["recurrence"] == RULE
    assert created["repeats"] == "RRULE:FREQ=DAILY;COUNT=30"


def test_deleting_a_series_by_its_id_needs_saying_so():
    calendars, api = account({"id": "series1", "recurrence": RULE})

    with pytest.raises(ValueError, match="whole_series=True"):
        calendars.delete_event("series1")
    api.events().delete.assert_not_called()

    calendars.delete_event("series1", whole_series=True)
    api.events().delete.assert_called_once()


def test_one_date_of_a_series_is_deleted_without_asking():
    calendars, api = account({"id": "series1_20261117", "recurringEventId": "series1"})

    calendars.delete_event("series1_20261117")

    api.events().delete.assert_called_once()


def test_changing_a_series_by_its_id_needs_saying_so():
    calendars, api = account({"id": "series1", "recurrence": RULE})

    with pytest.raises(ValueError, match="To change one date"):
        calendars.update_event("series1", title="neu")
