"""Authorize one Google account for calendars and show what the token really opens."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gcal import (  # noqa: E402
    SCOPES,
    CalendarAccount,
    authorize,
    load_credentials,
)
from store import client_secret_path, token_path  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("account", help="short name, e.g. personal")
    parser.add_argument(
        "--force", action="store_true", help="run consent again even if a token exists"
    )
    args = parser.parse_args()

    if not client_secret_path().exists():
        sys.exit(
            "OAuth client file missing. Download it from the Google Cloud Console and put it at:\n"
            f"  {client_secret_path()}"
        )

    creds = load_credentials(args.account)
    # A token from before writing existed does not carry the write scope.
    # Consent runs again on its own then, rather than failing at the first write.
    missing = [s for s in SCOPES if s not in (creds.scopes or [])] if creds else SCOPES
    if args.force or creds is None or missing:
        authorize(args.account)

    account = CalendarAccount(args.account)
    who = account.whoami()

    print(f"\naccount name : {who['account']}")
    print(f"calendars    : {who['calendars_readable']} readable")
    print(f"granted      : {', '.join(who['scopes'])}")
    print(f"access       : {who['access']}")
    print(f"token stored : {token_path(args.account)}")

    # The id is the one thing that cannot be guessed and has to be typed into
    # the MCP config, so it is printed here rather than left to be hunted for.
    print("\ncalendars, by the id each is called by:")
    for entry in account.list_calendars():
        mark = " (primary)" if entry["primary"] else ""
        print(f"  {entry['name']}{mark}\n    {entry['id']}")
    print("\nPass the id of the writable one as --calendar in the MCP config.")


if __name__ == "__main__":
    main()
