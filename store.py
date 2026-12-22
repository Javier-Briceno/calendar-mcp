"""Where this server's credentials live. Separate from the mail server on purpose.

The OAuth *client* can be the same one mail-mcp uses
(https://github.com/Javier-Briceno/mail-mcp), because a client is only the
identity of an application. The *token* is not shared: it is what actually
grants access, and keeping it here is what stops a mail process from holding a
credential that can change a calendar.
"""

from __future__ import annotations

import os
from pathlib import Path


def config_dir() -> Path:
    override = os.environ.get("CALENDAR_MCP_HOME")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    return Path(base) / "calendar-mcp-local"


def client_secret_path() -> Path:
    return config_dir() / "client_secret.json"


def token_path(account: str) -> Path:
    return config_dir() / "tokens" / f"{account}.json"
