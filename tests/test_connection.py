"""A missing token and a dropped connection, the two ways a call dies before Google answers."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from googleapiclient.discovery import build
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gcal  # noqa: E402
import server  # noqa: E402

CALENDARS = {"items": [{"id": "me@example.com", "summary": "Me", "timeZone": "Europe/Berlin"}]}


class Response(dict):
    status = 200
    reason = "OK"


class DropsFirst:
    """An HTTP connection that was closed while the server sat idle."""

    def __init__(self) -> None:
        self.attempts = 0

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        self.attempts += 1
        if self.attempts == 1:
            raise ConnectionResetError(10054, "closed by the remote host")
        return Response(status="200"), json.dumps(CALENDARS).encode()


def test_a_missing_token_is_reported_and_the_server_lives_on(monkeypatch):
    monkeypatch.setattr(gcal, "load_credentials", lambda account: None)
    mcp = server.build_server("someone", "")

    with pytest.raises(ToolError) as caught:
        asyncio.run(mcp.call_tool("whoami", {}))

    assert not isinstance(caught.value, UnexpectedToolError)
    assert "uv run python authorize.py someone" in str(caught.value)


def test_a_read_over_a_dropped_connection_is_tried_again(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    http = DropsFirst()
    account = gcal.CalendarAccount("someone", "me@example.com")
    account._api = build("calendar", "v3", http=http, static_discovery=True)

    assert account._entries() == CALENDARS["items"]
    assert http.attempts == 2
