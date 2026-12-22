"""Calendar MCP server: one process, one account, one writable calendar.

Reading reaches every calendar the account can see. Writing reaches exactly
one, and not because Google says so - it has no such permission - but because
the id is fixed at startup and no tool here accepts one.
"""

from __future__ import annotations

import argparse
import functools
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from gcal import CalendarAccount  # noqa: E402


def reported(lock: threading.Lock) -> Callable:
    """One tool call at a time, and a failure that says what failed.

    The MCP library hides the text of any exception that is not a ToolError,
    so every refusal and every Google error used to arrive as a bare
    'Error executing tool'. The lock is there because tools run in worker
    threads and the Google client shares one HTTP connection, which is not
    safe to use from two threads at once.
    """

    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def call(*args: Any, **kwargs: Any) -> Any:
            with lock:
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:
                    raise ToolError(f"{type(exc).__name__}: {exc}") from exc

        return call

    return wrap


def build_server(account: str, writable_calendar_id: str) -> MCPServer:
    calendars = CalendarAccount(account, writable_calendar_id)
    mcp = MCPServer(f"calendar-{account}")
    guarded = reported(threading.Lock())

    @mcp.tool()
    @guarded
    def whoami() -> dict[str, Any]:
        """Which account this server opened and which calendar it may write to.

        Asked of Google rather than assumed, so the answer is what is really
        true of this process right now.
        """
        return calendars.whoami()

    @mcp.tool()
    @guarded
    def list_calendars() -> list[dict[str, Any]]:
        """Every calendar this account can see, with the id each one is called by.

        'google_role' is what Google itself permits on that calendar, which is
        not the same question as 'writable_here': that one says whether this
        server would write to it, and it is true for exactly one calendar.
        """
        return calendars.list_calendars()

    @mcp.tool()
    @guarded
    def list_events(
        calendar_id: str = "",
        time_min: str = "",
        time_max: str = "",
        query: str = "",
        max_results: int = 25,
    ) -> list[dict[str, Any]]:
        """Events in a window, earliest first.

        Without calendar_id this reads the calendar this server writes to. Pass
        an id from list_calendars to read any other one.

        Dates may be written plainly: '2026-09-23' for a whole day or
        '2026-09-23T14:30' for a moment. Leaving time_min out means now, and
        leaving time_max out means a fortnight later. query searches the title,
        description and location, the way the search box in Google Calendar does.

        A repeating event is returned as the single occurrences it produces in
        the window, not as the one rule behind them.
        """
        return calendars.list_events(
            calendar_id=calendar_id,
            time_min=time_min,
            time_max=time_max,
            query=query,
            max_results=max_results,
        )

    @mcp.tool()
    @guarded
    def create_event(
        title: str,
        start: str,
        end: str = "",
        description: str = "",
        location: str = "",
        all_day: bool = False,
        reminder_minutes: int = 0,
        repeat: str = "",
    ) -> dict[str, Any]:
        """Put a new event in the one calendar this server may write to.

        There is no calendar argument anywhere in this tool, and there is no
        other tool that creates: whichever calendar was named at startup is the
        only one that can receive this.

        start and end are written plainly: '2026-09-24T14:30' for a time, or
        '2026-09-24' with all_day. Leaving end out means an hour later, or the
        whole of that one day. A time written without an offset is read in the
        time zone of the computer this server runs on.

        reminder_minutes is how long before it should sound, and that alert is
        what a phone shows as a notification. Leave it at 0 for none.

        repeat makes it a series, written as an iCalendar rule: start is then
        the first date. 'FREQ=DAILY;COUNT=30', 'FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20261220'.
        It needs COUNT or UNTIL, so a series cannot run on forever. The id
        returned is the series id: changing or deleting by it reaches every
        date, and needs whole_series=True there.
        """
        return calendars.create_event(
            title=title,
            start=start,
            end=end,
            description=description,
            location=location,
            all_day=all_day,
            reminder_minutes=reminder_minutes,
            repeat=repeat,
        )

    @mcp.tool()
    @guarded
    def update_event(
        event_id: str,
        title: str = "",
        start: str = "",
        end: str = "",
        description: str = "",
        location: str = "",
        reminder_minutes: int = -1,
        whole_series: bool = False,
    ) -> dict[str, Any]:
        """Change an event in the writable calendar. Only what is passed changes.

        The event_id comes from list_events. An event read from any other
        calendar cannot be changed here, whatever its id.

        Moving it needs only a new start: the event keeps the length it had.
        Passing both start and end sets both.

        An empty text leaves that field as it was, so there is no way to clear
        a description by passing nothing. reminder_minutes=0 removes the alert,
        and leaving it out keeps whatever the event already had.

        A date of a repeating series has its own id in list_events, and
        changing it changes that date only. The series id (series_id in
        list_events) reaches every date and is refused unless whole_series=True.
        """
        return calendars.update_event(
            event_id=event_id,
            title=title,
            start=start,
            end=end,
            description=description,
            location=location,
            reminder_minutes=reminder_minutes,
            whole_series=whole_series,
        )

    @mcp.tool()
    @guarded
    def delete_event(event_id: str, whole_series: bool = False) -> dict[str, Any]:
        """Delete an event from the writable calendar.

        As with the other two, no calendar can be named: an id belonging to
        another calendar is simply not found here.

        For a repeating series, the id of one date from list_events deletes
        that date only. The series id deletes every date and is refused
        unless whole_series=True.

        Google keeps it in that calendar's bin for about thirty days, so this
        is undoable from the Google Calendar interface, not from this server.
        """
        return calendars.delete_event(event_id, whole_series=whole_series)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", default=os.environ.get("CALENDAR_MCP_ACCOUNT"))
    parser.add_argument(
        "--calendar",
        default=os.environ.get("CALENDAR_MCP_WRITABLE", ""),
        help="id of the one calendar this server may write to",
    )
    args = parser.parse_args()

    if not args.account:
        raise SystemExit("pass --account NAME or set CALENDAR_MCP_ACCOUNT")

    build_server(args.account, args.calendar).run()


if __name__ == "__main__":
    main()
