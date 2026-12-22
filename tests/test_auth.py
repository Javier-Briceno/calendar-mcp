"""What happens to a stored token Google no longer accepts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gcal import load_credentials  # noqa: E402
from store import token_path  # noqa: E402


def test_a_revoked_token_counts_as_no_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CALENDAR_MCP_HOME", str(tmp_path))
    path = token_path("someone")
    path.parent.mkdir(parents=True)
    stored = json.dumps(
        {
            "token": "old-access",
            "refresh_token": "dead-refresh",
            "client_id": "client",
            "client_secret": "secret",
            "expiry": "2026-01-01T00:00:00Z",
        }
    )
    path.write_text(stored, encoding="utf-8")

    def refuse(self, request):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(Credentials, "refresh", refuse)

    assert load_credentials("someone") is None
    assert path.read_text(encoding="utf-8") == stored
