"""The rules that decide where a write goes, and where it stops.

Nothing here reaches Google. What is worth testing is the arithmetic that runs
before a call is made: which calendar was chosen, and the dates that Google
would otherwise accept while meaning something other than what was asked.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gcal import (  # noqa: E402
    READ_SCOPE,
    WRITE_SCOPE,
    CalendarAccount,
    _closing_edge,
    _shifted_all_day_end,
)

WRITABLE = "work@group.calendar.example.com"
ZONE = "Europe/Berlin"


class Configured(CalendarAccount):
    """A server as launched, with the token's grant stated instead of fetched.

    Only scopes are stubbed. Everything these tests exercise is the code that
    runs before any call, so no credential and no network are involved.
    """

    def __init__(self, calendar: str, scopes: tuple[str, ...]) -> None:
        super().__init__("alex", calendar)
        self._granted = list(scopes)

    @property
    def scopes(self) -> list[str]:
        return self._granted


def account(*, calendar: str = WRITABLE, scopes=(READ_SCOPE, WRITE_SCOPE)):
    return Configured(calendar, scopes)


def test_writes_go_to_the_configured_calendar():
    assert account()._writable() == WRITABLE


def test_a_server_without_a_calendar_refuses_to_write():
    # Reading falls back to 'primary'; writing must not, or a forgotten
    # argument silently becomes events in the main calendar.
    unset = account(calendar="")
    assert unset._target("") == "primary"
    with pytest.raises(RuntimeError, match="no default on purpose"):
        unset._writable()


def test_a_read_only_token_refuses_to_write():
    with pytest.raises(RuntimeError, match="reading only"):
        account(scopes=(READ_SCOPE,))._writable()


def test_a_timed_event_without_an_end_lasts_an_hour():
    edge = _closing_edge("2026-09-24T14:30", "", all_day=False, time_zone=ZONE)
    assert "T15:30" in edge["dateTime"]
    assert edge["timeZone"] == ZONE


def test_a_whole_day_event_ends_the_next_day():
    # Google stores the end as exclusive: an event 'on the 24th' that ends on
    # the 24th covers nothing at all.
    assert _closing_edge("2026-09-24", "", all_day=True, time_zone=ZONE) == {
        "date": "2026-09-25"
    }


def test_several_whole_days_end_after_the_last_one():
    assert _closing_edge("2026-09-24", "2026-09-26", all_day=True, time_zone=ZONE) == {
        "date": "2026-09-27"
    }


def test_moving_a_whole_day_event_keeps_how_many_days_it_covered():
    # 24th to 26th inclusive is three days; moved to the 30th it must still be.
    assert _shifted_all_day_end("2026-09-24", "2026-09-27", "2026-09-30") == "2026-10-03"


def test_an_unmoved_all_day_event_keeps_its_end():
    assert _shifted_all_day_end("2026-09-24", "2026-09-27", "") == "2026-09-27"


def test_access_names_which_of_the_two_things_is_missing():
    # Three states, not two: a token without the scope, a server without a
    # calendar, and the working case. Calling the first two both 'read-only'
    # is what sent authorize.py's own output wrong.
    assert "granted reading only" in account(scopes=(READ_SCOPE,))._access()
    assert "no calendar was named" in account(calendar="")._access()
    assert "only to the one named above" in account()._access()


@pytest.mark.parametrize("minutes, alerts", [(0, []), (15, [{"method": "popup", "minutes": 15}])])
def test_the_calendar_defaults_never_add_an_alert(monkeypatch, minutes, alerts):
    api = MagicMock()
    api.events().insert().execute.return_value = {"id": "event1"}
    monkeypatch.setattr(Configured, "api", api, raising=False)
    account().create_event("Dentist", "2026-12-23T10:00", reminder_minutes=minutes)
    body = api.events().insert.call_args.kwargs["body"]
    assert body["reminders"] == {"useDefault": False, "overrides": alerts}
