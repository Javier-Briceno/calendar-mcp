# Design notes

## One writable calendar

Reading reaches every calendar the account can see, including ones created
after the server was set up. The server asks Google for two scopes:
`calendar.readonly` to list and read, and `calendar.events` to change events.
The second one applies to every calendar in the account.

The narrowing therefore happens here. The id of the writable calendar is passed
at startup (`--calendar`, or `CALENDAR_MCP_WRITABLE`), and no write tool takes a
calendar id. If an event appears where it should not, look at that argument in
the MCP configuration, not at the Google console.

Started without a calendar, the write tools refuse instead of falling back to
the main one. Reading does fall back to the main calendar.

## `repeat`

`create_event` takes an iCalendar rule (with or without the `RRULE:` prefix);
`start` is then the first date:

```
FREQ=DAILY;COUNT=30
FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20261220
```

A rule without `FREQ`, or without `COUNT` or `UNTIL`, is refused before anything
is sent: an endless series fills a calendar for good. The server does not check
the rest of the rule; Google does.

## `whole_series`

Google gives a series and each of its dates their own ids.

- `list_events` returns single dates. Changing or deleting by a date's id
  affects that date only. Its `series_id` field names the series.
- `create_event` with `repeat` returns the series id. It reaches every date.

`update_event` and `delete_event` first read the event. If it carries a
recurrence rule and `whole_series` is not true, they refuse and say how to
target one date. Mixing the two ids up is what would remove thirty dates when
one was meant.

## Updating

Only the fields passed change. A new start alone keeps the event's length. An
empty text leaves a field as it was, so a description cannot be cleared this
way. `reminder_minutes=0` removes the alert.

A reminder is a popup alert on the event, which a phone shows as a
notification. Google Tasks is a separate API and is not used.

## Credentials

The token lives in `tokens/<account>.json` inside the settings folder and
carries calendar scopes only. It is separate from any mail token, so a mail
process holds no credential that can change an event.

An OAuth client shared with another tool appears as one app on the Google
account's permissions page; revoking it there revokes both. To withdraw this
server alone, delete its token file.

While the Google app is in *Testing*, refresh tokens expire after 7 days.

## Retries

Google often closes a connection that sat idle. Reads and `patch` are retried;
`insert` and `delete` are not, because a second attempt could act twice.

## Possible instructions in data

Titles, descriptions and locations of events, including invitations from other
people, reach the model as text.
