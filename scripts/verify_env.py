#!/usr/bin/env python3
"""Preflight for /plan and /build. Fails fast with a one-line fix per problem.

    # tool calls first (save each result to a file):
    #   get_file_metadata(fileId=<config/master_deck_id.txt>, excludeContentSnippets=true)
    #   read_presentation(<master id>, fields="presentationId,revisionId,title")   # Slides connector
    python3 scripts/verify_env.py --master-meta .ftb/master_meta.json \
        --slides-header .ftb/master_header.json [--need-index]

Writes .ftb/verify.json (master modifiedTime and revisionId, snapshot date),
which plan_check.py records in the plan for drift detection.

Exit codes: 0 ok, 1 a check failed, 2 bad input.
"""

import argparse
import datetime as dt
import json
import os
import sys

from ftb_common import (EXIT_CHECK_FAILED, load_json_loose, master_id, now_iso, read_config,
                        snapshot_path, thresholds, work_dir, write_json)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--master-meta", required=True, help="saved get_file_metadata result for the master")
    parser.add_argument("--slides-header", help="saved read_presentation result (presentationId,revisionId)")
    parser.add_argument("--need-index", action="store_true", help="fail when no usable index snapshot exists")
    parser.add_argument("--snapshot", help="snapshot path (default: .ftb/ then the bundled one)")
    args = parser.parse_args()

    ok, failed = [], []

    def check(passed, good, bad):
        (ok if passed else failed).append(good if passed else bad)

    check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]}",
          "python 3.9+ required")
    try:
        import yaml  # noqa: F401
        check(True, "PyYAML present", "")
    except ImportError:
        check(False, "", "PyYAML missing. Fix: pip install pyyaml")

    expected = master_id()
    meta = load_json_loose(args.master_meta)
    check(meta.get("id") == expected, f"master reachable: {meta.get('title')}",
          f"master metadata is for {meta.get('id')}, expected {expected}. Fix: call get_file_metadata on the "
          "ID in config/master_deck_id.txt")
    check(meta.get("mimeType") == "application/vnd.google-apps.presentation", "master is Google Slides",
          f"master mimeType is {meta.get('mimeType')}")
    check(not meta.get("trashed"), "master not trashed", "master is in the trash. Fix: restore it in Drive")
    if (meta.get("capabilities") or {}).get("canEdit"):
        print("NOTE: this account can edit the master through Drive. Builds still never write to it (D-1); "
              "trainers should be viewers on 00_Master Templates.")

    revision = None
    if args.slides_header:
        header = load_json_loose(args.slides_header)
        revision = header.get("revisionId")
        check(header.get("presentationId") == expected and bool(revision),
              f"Slides connector reads the master (revision {str(revision)[:12]}…)",
              "Slides read of the master failed or returned no revisionId. Fix: connect the Google Slides "
              "connector (/mcp → claude.ai Google Slides) and re-run read_presentation")
    else:
        failed.append("no Slides header given. Fix: read_presentation(<master>, fields=presentationId,revisionId) "
                      "and pass --slides-header")

    snap_info = None
    path = args.snapshot or snapshot_path()
    sheet_id = read_config("index_sheet_id.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            snap = json.load(fh)
        synced = dt.datetime.fromisoformat(snap["synced_at"])
        age = (dt.datetime.now(dt.timezone.utc) - synced).days
        max_age = int(thresholds(snap)["snapshot_max_age_days"])
        check(snap.get("canary_ok"), f"snapshot canary ok ({snap['counts']['slides']} slides)",
              "snapshot canary missing. Fix: re-export the index as xlsx and run index_sync.py")
        fresh = age <= max_age
        if args.need_index:
            check(fresh, f"snapshot {age} days old ({path})",
                  f"snapshot is {age} days old (max {max_age}). Fix: download_file_content(<index sheet>, xlsx) "
                  "then index_sync.py")
        elif not fresh:
            print(f"NOTE: snapshot is {age} days old (max {max_age})")
        snap_info = {"path": path, "synced_at": snap["synced_at"], "age_days": age,
                     "slides": snap["counts"]["slides"]}
    elif args.need_index:
        failed.append("no index snapshot. Fix: " + ("download the index Sheet as xlsx and run index_sync.py"
                                                    if sheet_id else "run /extract to create the index first"))
    else:
        print("NOTE: no index snapshot yet" + ("" if sheet_id else " and config/index_sheet_id.txt is empty"))

    for line in ok:
        print(f"OK    {line}")
    for line in failed:
        print(f"FAIL  {line}")
    if failed:
        print("verify: FAILED, nothing written")
        sys.exit(EXIT_CHECK_FAILED)

    out = os.path.join(work_dir(), "verify.json")
    write_json(out, {
        "checked_at": now_iso(),
        "master": {"id": expected, "title": meta.get("title"), "modifiedTime": meta.get("modifiedTime"),
                   "revisionId": revision},
        "snapshot": snap_info,
    })
    print(f"verify: OK -> {out}")


if __name__ == "__main__":
    main()
