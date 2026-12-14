#!/usr/bin/env python3
"""Download a Google Slides presentation as presentations.get JSON (read-only).

Use this when the Google Slides connector is not available in your Claude Code
session. It signs you in once with your own Google account (read-only scope)
and caches the token.

Setup, once:
  1. In a Google Cloud project, create an OAuth client of type "Desktop app"
     and download its JSON.
  2. Save it as ~/.config/training-builder/client_secret.json
     (or point TB_CLIENT_SECRET at it).
  3. pip install -r requirements.txt

Usage:
    python3 fetch_presentation.py --id <presentationId> --out master.json

Exit codes: 0 ok, 2 setup or API error. Writes nothing on failure.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/presentations.readonly"]
CONFIG = Path.home() / ".config" / "training-builder"


def credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token_path = CONFIG / "token.json"
    secret = Path(os.environ.get("TB_CLIENT_SECRET", CONFIG / "client_secret.json"))
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        if not secret.exists():
            raise FileNotFoundError(f"OAuth client file not found: {secret}")
        creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
    CONFIG.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", required=True, help="presentation ID (from the deck's URL)")
    ap.add_argument("--out", required=True, help="where to write the JSON")
    args = ap.parse_args()
    try:
        from googleapiclient.discovery import build

        service = build("slides", "v1", credentials=credentials(), cache_discovery=False)
        pres = service.presentations().get(presentationId=args.id).execute()
    except Exception as e:  # noqa: BLE001 - report any setup/API problem plainly
        print(f"ERROR: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(pres), encoding="utf-8")
    print(f"saved '{pres.get('title')}' ({len(pres.get('slides', []))} slides, revision {pres.get('revisionId')}) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
