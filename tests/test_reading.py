"""The parts of reading that do not need Google on the line.

Dates are the reason this file exists. The API refuses anything that is not a
full RFC 3339 timestamp, while a caller says '23 September', and an all-day
event is spelled with a different key than one that starts at half past two.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gcal import CalendarAccount, _edge, _rfc3339  # noqa: E402

WRITABLE = "work@group.calendar.example.com"
OTHER = "private@group.calendar.example.com"


def test_bare_date_starts_at_midnight():
    assert _rfc3339("2026-09-23").startswith("2026-09-23T00:00:00")


def test_bare_date_as_an_end_covers_the_whole_day():
    assert _rfc3339("2026-09-23", end_of_day=True).startswith("2026-09-23T23:59:59")


def test_a_moment_keeps_its_time_and_gains_an_offset():
    stamped = _rfc3339("2026-09-23T14:30")
    assert "T14:30" in stamped
    assert datetime.fromisoformat(stamped).tzinfo is not None


def test_a_full_timestamp_is_left_alone():
    assert _rfc3339("2026-09-23T14:30:00Z") == "2026-09-23T14:30:00Z"


def test_nonsense_says_what_a_date_should_look_like():
    with pytest.raises(ValueError, match="2026-09-23"):
        _rfc3339("next tuesday")


def test_all_day_and_timed_edges_are_told_apart():
    assert _edge({"date": "2026-09-23"}) == {"value": "2026-09-23", "all_day": True}
    assert _edge({"dateTime": "2026-09-23T14:30:00+02:00"})["all_day"] is False


def test_an_empty_calendar_id_means_the_writable_one():
    assert CalendarAccount("alex", WRITABLE)._target("") == WRITABLE


def test_without_a_configured_calendar_an_empty_id_falls_back_to_primary():
    assert CalendarAccount("alex")._target("") == "primary"


def test_a_named_calendar_is_read_as_asked():
    assert CalendarAccount("alex", WRITABLE)._target(OTHER) == OTHER


def test_events_say_whether_this_server_could_change_them():
    account = CalendarAccount("alex", WRITABLE)
    raw = {
        "id": "abc123",
        "summary": "Zahnarzt",
        "start": {"dateTime": "2026-09-24T09:00:00+02:00"},
        "end": {"dateTime": "2026-09-24T09:30:00+02:00"},
    }
    assert account._summarize(raw, WRITABLE)["writable_here"] is True
    assert account._summarize(raw, OTHER)["writable_here"] is False


def test_a_very_long_description_is_cut_rather_than_dumped():
    account = CalendarAccount("alex", WRITABLE)
    raw = {
        "id": "abc123",
        "start": {"date": "2026-09-24"},
        "end": {"date": "2026-09-25"},
        "description": "x" * 5_000,
    }
    summary = account._summarize(raw, WRITABLE)
    assert summary["description"].endswith("[...]")
    assert len(summary["description"]) < 5_000
    assert summary["title"] == "(no title)"
