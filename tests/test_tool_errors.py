"""What a caller sees when a tool fails.

These go through the MCP layer itself, because that layer is where the reason
used to be dropped. It turns a ToolError into an error result carrying its
text, but an UnexpectedToolError, which is what any other exception becomes,
reaches the caller as a bare 'Error executing tool' with the cause left on
the server's stderr.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402
from gcal import CalendarAccount  # noqa: E402


def failure(tool: str, arguments: dict) -> ToolError:
    mcp = server.build_server("someone", "")
    with pytest.raises(ToolError) as caught:
        asyncio.run(mcp.call_tool(tool, arguments))
    assert not isinstance(caught.value, UnexpectedToolError)
    return caught.value


def test_a_refused_write_says_why(monkeypatch):
    monkeypatch.setattr(CalendarAccount, "scopes", property(lambda self: []))

    text = str(failure("create_event", {"title": "t", "start": "2026-11-20"}))

    assert "RuntimeError" in text
    assert "without --calendar" in text


def test_an_unexpected_failure_keeps_its_text(monkeypatch):
    def broken(self):
        raise ConnectionResetError("the connection was closed by the remote host")

    monkeypatch.setattr(CalendarAccount, "_entries", broken)

    text = str(failure("list_calendars", {}))

    assert "ConnectionResetError: the connection was closed" in text


def test_arguments_are_still_described_to_the_caller():
    # functools.wraps has to carry the signature through, or the tool would
    # be advertised with no parameters at all.
    mcp = server.build_server("someone", "")
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    properties = tools["create_event"].input_schema["properties"]
    assert {"title", "start", "description", "reminder_minutes"} <= set(properties)
