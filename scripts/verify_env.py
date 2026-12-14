#!/usr/bin/env python3
"""Preflight for /plan, /build and /reindex. Fails fast with a one-line fix per problem.

    # tool calls first (save each result to a file), see skills/verify:
    #   search_files(parentId = <index folder>) -> index_store.py latest; download_file_content -> index_store.py load
    #   get_file_metadata(<master_deck_id>), get_file_metadata(<release deck_id>)
    #   read_presentation(<master id>, fields="presentationId,revisionId,title")   # Slides connector
    python3 scripts/verify_env.py --master-meta .ftb/master_meta.json --release-meta .ftb/release_meta.json \
        --slides-header .ftb/master_header.json

Checks: Python and PyYAML; the loaded index (.ftb/index/current.json) is the
latest version on Drive and valid; the master and the release deck the index
names are reachable Google Slides files; the Slides connector reads the master.
Notes when the master changed after the latest re-index (builds are unaffected:
they copy the release deck). Writes .ftb/verify.json.

Exit codes: 0 ok, 1 a check failed, 2 bad input.
"""

import argparse
import os
import sys

from ftb_common import (EXIT_CHECK_FAILED, current_index_path, load_index, load_json_loose, now_iso, validate_index,
                        work_dir, write_json, yaml)

SLIDES_MIME = "application/vnd.google-apps.presentation"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--master-meta", required=True, help="saved get_file_metadata result for the master")
    parser.add_argument("--release-meta", help="saved get_file_metadata result for the index's release deck")
    parser.add_argument("--slides-header", help="saved read_presentation result (presentationId,revisionId)")
    parser.add_argument("--index", help="default .ftb/index/current.json")
    args = parser.parse_args()

    ok, failed, notes = [], [], []

    def check(passed, good, bad):
        (ok if passed else failed).append(good if passed else bad)

    check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]}", "python 3.9+ required")
    check(yaml is not None, "PyYAML present", "PyYAML missing. Fix: pip install pyyaml")

    path = args.index or current_index_path()
    if not os.path.exists(path):
        print(f"FAIL  no index loaded ({path}). Fix: download the latest index version and run index_store.py load")
        sys.exit(EXIT_CHECK_FAILED)
    snap = load_index(path)
    latest_path = os.path.join(work_dir("index"), "latest.json")
    latest = load_json_loose(latest_path) if os.path.exists(latest_path) else {}
    check(latest.get("version") == snap["version"], f"index v{snap['version']:03d} is the latest on Drive",
          f"loaded index is v{snap['version']:03d}, Drive's latest is v{latest.get('version', '?')}. "
          "Fix: list the Index folder, run index_store.py latest, download and load that version")
    problems = validate_index(snap)
    live = [r for r in snap["slides"] if r["status"] != "retired"]
    check(not problems, f"index valid: {len(live)} live slides ({snap['kind']} {snap['created_at'][:10]} "
                        f"by {snap['created_by']})",
          f"index has {len(problems)} problems, first: {problems[0] if problems else ''}")
    if not live:
        notes.append("the index is empty: a maintainer runs /reindex for the baseline")

    expected = str(snap.get("master_deck_id") or "")
    meta = load_json_loose(args.master_meta)
    check(meta.get("id") == expected, f"master reachable: {meta.get('title')}",
          f"master metadata is for {meta.get('id')}, expected {expected} (from the index)")
    check(meta.get("mimeType") == SLIDES_MIME, "master is Google Slides", f"master mimeType is {meta.get('mimeType')}")
    check(not meta.get("trashed"), "master not trashed", "master is in the trash. Fix: restore it in Drive")
    indexed = snap.get("master_modified")
    if indexed and meta.get("modifiedTime") and meta["modifiedTime"] > indexed:
        notes.append(f"the master changed after the latest re-index ({indexed[:16]}). Builds use the release deck "
                     f"of v{snap['version']:03d} and are unaffected; a maintainer runs /reindex to publish the edits")

    release = snap.get("release") or {}
    if release.get("deck_id"):
        if args.release_meta:
            rmeta = load_json_loose(args.release_meta)
            check(rmeta.get("id") == release["deck_id"] and rmeta.get("mimeType") == SLIDES_MIME
                  and not rmeta.get("trashed"), f"release deck reachable: {rmeta.get('title')}",
                  f"release deck {release['deck_id']} unreachable or trashed (got {rmeta.get('id')}). Fix: restore "
                  "it in Drive, or a maintainer reverts to an earlier index version")
            if (rmeta.get("capabilities") or {}).get("canEdit") and not (
                    rmeta.get("contentRestrictions") or [{}])[0].get("readOnly"):
                notes.append("the release deck is editable and not locked: lock it (update_file readOnly=true)")
        else:
            failed.append(f"no release deck metadata. Fix: get_file_metadata(fileId={release['deck_id']})")

    revision = None
    if args.slides_header:
        header = load_json_loose(args.slides_header)
        revision = header.get("revisionId")
        check(header.get("presentationId") == expected and bool(revision),
              f"Slides connector reads the master (revision {str(revision)[:12]}…)",
              "Slides read of the master failed. Fix: connect Google Slides (/mcp → claude.ai Google Slides)")
    else:
        failed.append("no Slides header given. Fix: read_presentation(<master>, fields=presentationId,revisionId)")

    for line in ok:
        print(f"OK    {line}")
    for line in notes:
        print(f"NOTE  {line}")
    for line in failed:
        print(f"FAIL  {line}")
    if failed:
        print("verify: FAILED, nothing written")
        sys.exit(EXIT_CHECK_FAILED)
    out = os.path.join(work_dir(), "verify.json")
    write_json(out, {"checked_at": now_iso(),
                     "index": {"version": snap["version"], "hash": snap["hash"], "path": path},
                     "master": {"id": expected, "title": meta.get("title"), "modifiedTime": meta.get("modifiedTime"),
                                "revisionId": revision},
                     "release": release})
    print(f"verify: OK -> {out}")


if __name__ == "__main__":
    main()
