# calendar-mcp

[![tests](https://github.com/Javier-Briceno/calendar-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/Javier-Briceno/calendar-mcp/actions/workflows/tests.yml)

A local MCP server that lets an AI assistant read your Google calendars and change events in one of them. You choose that calendar at startup. Each account runs its own process.

## Example

Deleting a whole repeating series needs an explicit `whole_series=True` (output of the real code against a stand-in Google API):

```
delete_event(event_id="series1")

Error executing tool delete_event: ValueError: 'series1' is a whole repeating
series (RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=10). To delete one date, use that
date's id from list_events. To delete every date, pass whole_series=True.
```

## How changes stay in one calendar

The tools that change events do not accept a calendar id, so they always use the calendar chosen at startup. Google does not enforce this. The permission the server asks for (`calendar.events`) covers **all** calendars of the account, and anyone with the token file could change events in every calendar the account can edit.

## Tools

| Tool | What it does |
|---|---|
| `whoami`, `list_calendars` | Account, writable calendar, granted scopes, calendar ids (first page of Google's list) |
| `list_events` | A time window, earliest first; repeating events as single dates |
| `create_event` | In the writable calendar. `repeat` takes a rule such as `FREQ=WEEKLY;BYDAY=MO,TH;COUNT=10` |
| `update_event`, `delete_event` | In the writable calendar. A whole series needs `whole_series=true` |

How series and dates behave: [docs/design.md](docs/design.md).

## Setup

Needs Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Javier-Briceno/calendar-mcp
cd calendar-mcp
uv sync --locked
```

1. In the Google Cloud Console enable the Google Calendar API and create an OAuth client with the redirect URI `http://127.0.0.1:8080/callback`.
2. Save its JSON as `client_secret.json` in `%LOCALAPPDATA%\calendar-mcp-local\` (elsewhere `~/.local/share/calendar-mcp-local/`; `CALENDAR_MCP_HOME` overrides it). The client of [mail-mcp](https://github.com/Javier-Briceno/mail-mcp) can be reused; it is not required.
3. Run `uv run python authorize.py personal`. It lists your calendars with their ids.
4. Register, for example in Claude Code:

```bash
claude mcp add --scope user calendar-personal -- uv run --directory /path/to/calendar-mcp python server.py --account personal --calendar CALENDAR_ID
```

Without `--calendar` (or the variable `CALENDAR_MCP_WRITABLE`) the write tools refuse.

## Tests

```bash
uv run --locked python -m pytest tests -q
```

35 tests passed on 2026-12-23. They cover dates, the choice of calendar, series rules and tool errors. None contacts Google.

## Limits

- A time without an offset is read in the time zone of the computer running the server, not of the calendar.
- A series must have `COUNT` or `UNTIL`. The server sets no maximum number of dates. `update_event` cannot change the rule.
- Deleted events stay in the calendar's bin for about 30 days.
- Used on Windows. On Linux only the tests are checked.
- Event text goes to whatever model your MCP client uses, and an invitation can contain instructions aimed at that model.

## Use of AI

Most of the code was written with AI coding assistants. This repository starts from a clean copy, so it does not include the earlier commits.

## Licence

MIT
