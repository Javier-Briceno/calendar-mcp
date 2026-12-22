"""Google Calendar over the ordinary REST API.

Reading covers every calendar the account can see. Writing goes to one
calendar and only one: the id passed at startup. No tool takes
a calendar id for a write, so there is nothing to point somewhere else.

The OAuth dance below is the same one mail-mcp runs
(https://github.com/Javier-Briceno/mail-mcp), copied rather than imported: the
two repos stay independent and can share the registered redirect.
"""

from __future__ import annotations

import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from store import client_secret_path, token_path

# Two scopes because they answer different questions. readonly is what lists
# the calendars and reads them all; events is what allows a change, and Google
# grants it over every calendar in the account, there being no narrower one.
# Which calendar is actually written to is decided below, not here.
READ_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events"
SCOPES = [READ_SCOPE, WRITE_SCOPE]

# 127.0.0.1 rather than localhost: on Windows localhost often resolves to ::1
# first, and the callback server would never be reached. Google also treats the
# two spellings as different addresses, so this must match what is registered.
CALLBACK_PORT = 8080
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"

DEFAULT_WINDOW_DAYS = 14
DEFAULT_EVENT_MINUTES = 60
DESCRIPTION_LIMIT = 2_000

# The server sits idle for hours between calls, and by then Google has
# usually closed the kept-alive connection; the first request over it fails.
# Retried only where a second attempt cannot do something twice: reads and
# patch. An insert or delete that may have gone through is not repeated.
RETRIES = 2


def _wait_for_code(expected_state: str) -> str:
    captured: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            captured.update(
                {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            )
            good = "code" in captured and captured.get("state") == expected_state
            message = (
                "Authorized. You can close this tab."
                if good
                else "Authorization failed. Check the terminal."
            )
            body = f"<html><body><p>{message}</p></body></html>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:
            pass

    with HTTPServer(("127.0.0.1", CALLBACK_PORT), Handler) as server:
        server.handle_request()

    if captured.get("state") != expected_state:
        raise RuntimeError("state did not match the one we sent - aborted")
    if "code" not in captured:
        raise RuntimeError(f"no authorization code in callback: {captured}")
    return captured["code"]


def authorize(account: str) -> Credentials:
    flow = Flow.from_client_secrets_file(
        str(client_secret_path()), scopes=SCOPES, redirect_uri=REDIRECT_URI
    )
    # offline is what asks Google for a refresh token at all; without it the
    # access token expires in an hour and nothing can renew it.
    auth_url, state = flow.authorization_url(
        access_type="offline", prompt="consent", include_granted_scopes="false"
    )

    print(f"Sign in as the account you want to call '{account}'.")
    print(f"If no browser opens, paste this:\n{auth_url}\n")
    webbrowser.open(auth_url)

    flow.fetch_token(code=_wait_for_code(state))
    save_credentials(account, flow.credentials)
    return flow.credentials


def save_credentials(account: str, creds: Credentials) -> None:
    path = token_path(account)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json(), encoding="utf-8")


def load_credentials(account: str) -> Credentials | None:
    path = token_path(account)
    if not path.exists():
        return None

    # No scope list passed on purpose: the file records what Google actually
    # granted, and overriding it here would make a read-only token claim it
    # can write.
    creds = Credentials.from_authorized_user_file(str(path))
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        # Testing-mode OAuth apps lose their refresh tokens after 7 days.
        # A dead token means consent again, the same as having none.
        try:
            creds.refresh(Request())
        except RefreshError:
            return None
        save_credentials(account, creds)
        return creds
    return None


def _rfc3339(value: str, *, end_of_day: bool = False) -> str:
    """What the caller typed, turned into the timestamp the API insists on.

    A bare date is the useful case: 'from the 23rd' means midnight and
    'until the 23rd' means the end of that day, not its first second.
    """
    text = value.strip()
    if not text:
        raise ValueError("empty timestamp")
    if text.endswith("Z") or "+" in text[10:]:
        return text

    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(
            f"cannot read '{value}' as a date. Use 2026-09-23 or 2026-09-23T14:30"
        ) from exc

    if len(text) == 10 and end_of_day:
        moment = moment.replace(hour=23, minute=59, second=59)
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.isoformat()


def _edge(edge: dict[str, Any]) -> dict[str, Any]:
    """One end of an event. Google spells all-day and timed events differently."""
    if "date" in edge:
        return {"value": edge["date"], "all_day": True}
    return {"value": edge.get("dateTime", ""), "all_day": False}


def _day_after(date_text: str) -> str:
    moment = datetime.fromisoformat(date_text[:10]) + timedelta(days=1)
    return moment.date().isoformat()


def _shifted_all_day_end(was_start: str, was_end: str, new_start: str) -> str:
    """Where a moved all-day event stops, keeping however many days it covered."""
    if not new_start:
        return was_end
    span = datetime.fromisoformat(was_end[:10]) - datetime.fromisoformat(was_start[:10])
    return (datetime.fromisoformat(new_start[:10]) + span).date().isoformat()


def _edge_body(value: str, *, all_day: bool, time_zone: str) -> dict[str, Any]:
    """One end of an event, in the shape the API wants it written."""
    if all_day:
        return {"date": value[:10]}
    return {"dateTime": _rfc3339(value), "timeZone": time_zone}


def _closing_edge(start: str, end: str, *, all_day: bool, time_zone: str) -> dict[str, Any]:
    """Where an event stops, filled in when the caller did not say.

    All-day events end the day *after* the last one they cover, which is how
    Google stores them and not how anyone says it: asked for a whole-day event
    on the 24th, a caller means the 24th, and an end of the 24th would store
    an event covering nothing.
    """
    if all_day:
        return {"date": _day_after(end or start)}
    if end:
        return _edge_body(end, all_day=False, time_zone=time_zone)

    stop = datetime.fromisoformat(_rfc3339(start)) + timedelta(
        minutes=DEFAULT_EVENT_MINUTES
    )
    return {"dateTime": stop.isoformat(), "timeZone": time_zone}


def _rrule(repeat: str) -> str:
    """A repeat rule as Google stores it, refused before it is sent if it is not one.

    A series that ends nowhere fills the calendar for good, and deleting it
    later means finding the one id that names the whole of it. So a rule
    without COUNT or UNTIL is refused here rather than accepted.
    """
    rule = repeat.strip()
    if rule.upper().startswith("RRULE:"):
        rule = rule[6:]
    parts = dict(
        piece.split("=", 1) for piece in rule.upper().split(";") if "=" in piece
    )
    if "FREQ" not in parts:
        raise ValueError(
            f"'{repeat}' is not a repeat rule. Write it like "
            "FREQ=WEEKLY;BYDAY=MO,WE;COUNT=10 or FREQ=DAILY;UNTIL=20261220"
        )
    if "COUNT" not in parts and "UNTIL" not in parts:
        raise ValueError(
            "a repeating event needs an end: add COUNT=n or UNTIL=YYYYMMDD"
        )
    return f"RRULE:{rule.upper()}"


class CalendarAccount:
    label = "google-calendar"

    def __init__(self, account: str, writable_calendar_id: str = "") -> None:
        self.account = account
        self.writable_calendar_id = writable_calendar_id.strip()
        self._api = None
        self._creds: Credentials | None = None

    @property
    def api(self):
        if self._api is None:
            creds = load_credentials(self.account)
            if creds is None:
                # Not SystemExit: inside a tool call that ends the worker or
                # the whole process, and the caller is left waiting.
                raise RuntimeError(
                    f"no usable token for '{self.account}'. Run:\n"
                    f"  uv run python authorize.py {self.account}"
                )
            self._creds = creds
            self._api = build("calendar", "v3", credentials=creds)
        return self._api

    @property
    def scopes(self) -> list[str]:
        self.api  # noqa: B018 - loading the token is what fills in the scopes
        return list(self._creds.scopes or []) if self._creds else []

    @property
    def can_write(self) -> bool:
        return WRITE_SCOPE in self.scopes

    def _target(self, calendar_id: str) -> str:
        """Which calendar a read meant. Empty means the one this server writes to."""
        wanted = (calendar_id or "").strip()
        if wanted:
            return wanted
        return self.writable_calendar_id or "primary"

    def _writable(self) -> str:
        """The one calendar a write may touch, or a refusal.

        Reading falls back to 'primary' when no calendar was configured.
        Writing must not: a server started without --calendar would then quietly
        create events in whatever Google considers the main calendar, which is
        exactly the accident this whole design exists to prevent.

        Raised rather than exited, so the caller is told and the server lives.
        """
        if not self.writable_calendar_id:
            raise RuntimeError(
                "this server was started without --calendar, so it may not "
                "write anywhere. Writing has no default on purpose."
            )
        if not self.can_write:
            raise RuntimeError(
                f"the token for '{self.account}' grants reading only. Run:\n"
                f"  uv run python authorize.py {self.account}"
            )
        return self.writable_calendar_id

    def _writable_time_zone(self) -> str:
        """The writable calendar's own zone, sent along with every timed edge."""
        for entry in self._entries():
            if entry["id"] == self.writable_calendar_id:
                return entry.get("timeZone", "")
        return ""

    def _entries(self) -> list[dict[str, Any]]:
        return (
            self.api.calendarList().list().execute(num_retries=RETRIES).get("items", [])
        )

    def whoami(self) -> dict[str, Any]:
        entries = self._entries()
        writable = next(
            (e for e in entries if e["id"] == self.writable_calendar_id), None
        )
        return {
            "account": self.account,
            "provider": self.label,
            "calendars_readable": len(entries),
            "writable_calendar_id": self.writable_calendar_id or "none configured",
            "writable_calendar_name": writable["summary"] if writable else "",
            "scopes": self.scopes,
            "access": self._access(),
        }

    def _access(self) -> str:
        """What this process may do, kept apart from why.

        Two different things can stop a write, and calling both of them
        'read-only' hides which one it was: a token that was never granted the
        scope, and a server started without a calendar to write to.
        """
        if not self.can_write:
            return "read-only: this token was granted reading only"
        if not self.writable_calendar_id:
            return (
                "reads every calendar, writes nowhere: "
                "no calendar was named at startup"
            )
        return "reads every calendar, writes only to the one named above"

    def list_calendars(self) -> list[dict[str, Any]]:
        out = []
        for entry in self._entries():
            out.append(
                {
                    "id": entry["id"],
                    "name": entry.get("summary", ""),
                    "primary": entry.get("primary", False),
                    "time_zone": entry.get("timeZone", ""),
                    "google_role": entry.get("accessRole", ""),
                    "writable_here": entry["id"] == self.writable_calendar_id,
                }
            )
        return out

    def list_events(
        self,
        calendar_id: str = "",
        time_min: str = "",
        time_max: str = "",
        query: str = "",
        max_results: int = 25,
    ) -> list[dict[str, Any]]:
        target = self._target(calendar_id)
        start = (
            _rfc3339(time_min) if time_min else datetime.now(timezone.utc).isoformat()
        )
        if time_max:
            end = _rfc3339(time_max, end_of_day=True)
        else:
            end = (
                datetime.fromisoformat(start) + timedelta(days=DEFAULT_WINDOW_DAYS)
            ).isoformat()

        request = {
            "calendarId": target,
            "timeMin": start,
            "timeMax": end,
            "maxResults": max_results,
            # A weekly meeting is one stored event; singleEvents turns it into
            # the occurrences a human means when asking what is on Thursday.
            "singleEvents": True,
            "orderBy": "startTime",
        }
        if query:
            request["q"] = query

        items = (
            self.api.events().list(**request).execute(num_retries=RETRIES).get("items", [])
        )
        return [self._summarize(event, target) for event in items]

    def create_event(
        self,
        title: str,
        start: str,
        end: str = "",
        description: str = "",
        location: str = "",
        all_day: bool = False,
        reminder_minutes: int = 0,
        repeat: str = "",
    ) -> dict[str, Any]:
        target = self._writable()
        zone = self._writable_time_zone()

        body: dict[str, Any] = {
            "summary": title,
            "start": _edge_body(start, all_day=all_day, time_zone=zone),
            "end": _closing_edge(start, end, all_day=all_day, time_zone=zone),
        }
        if repeat.strip():
            body["recurrence"] = [_rrule(repeat)]
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        # Without this field Google applies the calendar's default alerts, also
        # when none was asked for. A popup is what the phone shows.
        body["reminders"] = {
            "useDefault": False,
            "overrides": [{"method": "popup", "minutes": reminder_minutes}]
            if reminder_minutes > 0
            else [],
        }

        created = self.api.events().insert(calendarId=target, body=body).execute()
        return self._summarize(created, target)

    def update_event(
        self,
        event_id: str,
        title: str = "",
        start: str = "",
        end: str = "",
        description: str = "",
        location: str = "",
        reminder_minutes: int = -1,
        whole_series: bool = False,
    ) -> dict[str, Any]:
        target = self._writable()
        self._guard_series(target, event_id, whole_series, "change")
        zone = self._writable_time_zone()

        body: dict[str, Any] = {}
        if title:
            body["summary"] = title
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if reminder_minutes >= 0:
            body["reminders"] = {
                "useDefault": False,
                "overrides": (
                    [{"method": "popup", "minutes": reminder_minutes}]
                    if reminder_minutes > 0
                    else []
                ),
            }

        if start or end:
            body.update(self._moved(event_id, target, start, end, zone))

        changed = (
            self.api.events()
            .patch(calendarId=target, eventId=event_id, body=body)
            .execute(num_retries=RETRIES)
        )
        return self._summarize(changed, target)

    def _moved(
        self, event_id: str, calendar_id: str, start: str, end: str, zone: str
    ) -> dict[str, Any]:
        """New start and end, reading the old ones to fill in what was not said.

        Moving an appointment means moving the whole of it: a new start with no
        new end would otherwise leave the event ending before it begins, or
        silently stretched. So the current event is fetched and its length kept.
        """
        current = (
            self.api.events()
            .get(calendarId=calendar_id, eventId=event_id)
            .execute(num_retries=RETRIES)
        )
        was_start = _edge(current.get("start", {}))
        was_end = _edge(current.get("end", {}))
        all_day = was_start["all_day"]

        if all_day:
            return {
                "start": _edge_body(start or was_start["value"], all_day=True, time_zone=zone),
                "end": {
                    "date": (
                        _day_after(end)
                        if end
                        else _shifted_all_day_end(
                            was_start["value"], was_end["value"], start
                        )
                    )
                },
            }

        new_start = _rfc3339(start) if start else was_start["value"]
        if end:
            new_end = _rfc3339(end)
        else:
            length = datetime.fromisoformat(was_end["value"]) - datetime.fromisoformat(
                was_start["value"]
            )
            new_end = (datetime.fromisoformat(new_start) + length).isoformat()

        return {
            "start": {"dateTime": new_start, "timeZone": zone},
            "end": {"dateTime": new_end, "timeZone": zone},
        }

    def _guard_series(
        self, calendar_id: str, event_id: str, whole_series: bool, action: str
    ) -> None:
        """Refuse to touch a whole series unless that was asked for in so many words.

        Google gives the series and each of its dates their own id, and the
        series id reaches every date at once. list_events hands out the date
        ids; the series id comes back from create_event. Mixing the two up is
        the accident that removes thirty dates when one was meant.
        """
        event = (
            self.api.events()
            .get(calendarId=calendar_id, eventId=event_id)
            .execute(num_retries=RETRIES)
        )
        if event.get("recurrence") and not whole_series:
            raise ValueError(
                f"'{event_id}' is a whole repeating series "
                f"({' '.join(event['recurrence'])}). To {action} one date, use "
                f"that date's id from list_events. To {action} every date, "
                f"pass whole_series=True."
            )

    def delete_event(self, event_id: str, whole_series: bool = False) -> dict[str, Any]:
        target = self._writable()
        self._guard_series(target, event_id, whole_series, "delete")
        self.api.events().delete(calendarId=target, eventId=event_id).execute()
        return {
            "deleted": event_id,
            "calendar_id": target,
            "recoverable": "in the calendar's bin for about 30 days",
        }

    def _summarize(self, event: dict[str, Any], calendar_id: str) -> dict[str, Any]:
        description = event.get("description", "")
        if len(description) > DESCRIPTION_LIMIT:
            description = description[:DESCRIPTION_LIMIT] + "\n[...]"

        start = _edge(event.get("start", {}))
        end = _edge(event.get("end", {}))
        return {
            "id": event["id"],
            "title": event.get("summary", "(no title)"),
            "start": start["value"],
            "end": end["value"],
            "all_day": start["all_day"],
            "location": event.get("location", ""),
            "description": description,
            "status": event.get("status", ""),
            # Which of the two ids this is decides what a change or delete
            # reaches: an occurrence id touches that one date, a series id
            # every date of the series.
            "repeats": " ".join(event.get("recurrence", [])),
            "series_id": event.get("recurringEventId", ""),
            "calendar_id": calendar_id,
            # Says outright whether this server could change this event, so a
            # caller never has to guess from the id.
            "writable_here": calendar_id == self.writable_calendar_id,
        }
