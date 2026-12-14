#!/usr/bin/env python3
"""The slide index's versions on Google Drive: create the first one, find the latest, load one.

    # once, by a maintainer (/setup): the empty version 0, to upload into 00_Master Templates/Index
    python3 scripts/index_store.py init --master <master deck id> --folders .ftb/setup/folders.json --by "Name"
    # every run: list the Index folder (search_files "parentId = '<index folder>'"), save the result, then
    python3 scripts/index_store.py latest --listing .ftb/index/listing.json [--expect 3]
    # download_file_content(fileId=<that file>) saved as returned, then
    python3 scripts/index_store.py load --download .ftb/index/download.json [--no-current]

Versions are files named index_v000.json, index_v001.json, … Each is written once
and never edited: a change is a new version (/reindex). `latest` fails when two
files claim the same version (two maintainers published at once), and with
--expect N it refuses (exit 3) unless N is still the latest, so a publish never
overwrites someone else's. `load` checks the format and the document's own hash
(catches truncated downloads), validates the index, and caches it as
.ftb/index/index_vNNN.json and, unless --no-current, as .ftb/index/current.json,
which the other scripts read by default.

Exit codes: 0 ok, 1 index invalid or duplicate versions, 2 bad input, 3 --expect failed.
"""

import argparse
import os
import sys

from ftb_common import (DEFAULT_MODULES, DEFAULT_THRESHOLDS, EXIT_BAD_INPUT, EXIT_CHECK_FAILED, EXIT_GUARD,
                        INDEX_FILE_RE, SEED_REGISTRY, current_index_path, fail, index_document, index_file,
                        load_index, load_json_loose, now_iso, today, validate_index, work_dir, write_index, write_json)

DRIVE_KEYS = ["academy_folder", "root", "master_templates", "index", "releases", "ingestion_inbox",
              "ingestion_converted", "trainings", "archive"]


def listed_files(listing):
    if isinstance(listing, dict):
        for key in ("files", "items", "results"):
            if isinstance(listing.get(key), list):
                return listing[key]
    return listing if isinstance(listing, list) else []


def versions_in(listing):
    found = {}
    for entry in listed_files(listing):
        title = str(entry.get("title") or entry.get("name") or "")
        match = INDEX_FILE_RE.match(title)
        if match and not entry.get("trashed"):
            found.setdefault(int(match.group(1)), []).append({"file_id": entry.get("id"), "title": title,
                                                              "created": entry.get("createdTime", "")})
    return found


def init(args):
    folders = load_json_loose(args.folders) if args.folders else {}
    drive = {key: str(folders.get(key) or "") for key in DRIVE_KEYS}
    if not drive["index"]:
        fail(EXIT_BAD_INPUT, "folders.json has no 'index' folder ID: create the Drive folders first (/setup)")
    date = str(today())
    snap = {
        "version": 0, "kind": "init", "created_at": now_iso(), "created_by": args.by,
        "parent_version": None, "parent_hash": "",
        "master_deck_id": args.master, "master_modified": "", "master_revision": "",
        "release": {}, "releases": [], "drive": drive,
        "modules": [{"module_id": m, "name": n, "status": "active"} for m, n in DEFAULT_MODULES],
        "topics": [],
        "client_registry": [{"term": t, "kind": k, "client": c, "added": date} for t, k, c in SEED_REGISTRY],
        "thresholds": dict(DEFAULT_THRESHOLDS),
        "order": [], "slides": [], "changes": {"note": "empty index; /reindex creates the baseline as version 1"},
    }
    out = os.path.join(work_dir("index"), index_file(0))
    write_index(out, index_document(snap))
    print(f"version 0 (empty index, master {args.master}) -> {out}")
    print(f"upload it as '{index_file(0)}' into the Index folder {drive['index']}")


def latest(args):
    found = versions_in(load_json_loose(args.listing))
    if not found:
        fail(EXIT_CHECK_FAILED, "no index_vNNN.json in the listing: is it the Index folder? /setup creates version 0")
    duplicates = {v: files for v, files in found.items() if len(files) > 1}
    if duplicates:
        for version, files in sorted(duplicates.items()):
            print(f"DUPLICATE  {index_file(version)}: " + ", ".join(f["file_id"] for f in files))
        fail(EXIT_CHECK_FAILED, "two files claim the same version: a maintainer trashes the one published second")
    top = max(found)
    gaps = sorted(set(range(top + 1)) - set(found))
    entry = dict(found[top][0], version=top, versions=sorted(found))
    write_json(os.path.join(work_dir("index"), "latest.json"), entry)
    print(f"latest: {entry['title']} ({entry['file_id']}); {len(found)} versions"
          + (f"; missing {', '.join(map(str, gaps))} (trashed)" if gaps else ""))
    if args.expect is not None and top != args.expect:
        print(f"GUARD: expected version {args.expect} to be the latest, found {top}: someone published meanwhile. "
              "Start the re-index again from the new version", file=sys.stderr)
        sys.exit(EXIT_GUARD)


def load(args):
    snap = load_index(args.download)
    problems = validate_index(snap)
    if problems:
        for problem in problems[:50]:
            print(f"INVALID: {problem}")
        fail(EXIT_CHECK_FAILED, f"index version {snap['version']} is invalid ({len(problems)} problems)")
    if args.version is not None and snap["version"] != args.version:
        fail(EXIT_BAD_INPUT, f"the download is version {snap['version']}, expected {args.version}")
    doc = index_document(snap)
    targets = [os.path.join(work_dir("index"), index_file(snap["version"]))]
    if not args.no_current:
        targets.append(current_index_path())
    for path in targets:
        write_index(path, doc)
    live = sum(1 for r in snap["slides"] if r["status"] != "retired")
    print(f"index version {snap['version']} ({snap['kind']}, {snap['created_at']} by {snap['created_by']}): "
          f"{live} live slides, release deck {(snap.get('release') or {}).get('deck_id') or 'none yet'}, "
          f"hash {doc['hash']}")
    print("cached: " + ", ".join(targets))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--master", required=True, help="master deck file ID")
    i.add_argument("--folders", help="JSON with the Drive folder IDs (index, releases, trainings, …)")
    i.add_argument("--by", required=True)
    la = sub.add_parser("latest")
    la.add_argument("--listing", required=True, help="saved search_files result for the Index folder")
    la.add_argument("--expect", type=int, help="refuse unless this version is still the latest")
    lo = sub.add_parser("load")
    lo.add_argument("--download", required=True, help="saved download_file_content result, or the JSON file")
    lo.add_argument("--version", type=int, help="refuse unless the file is this version")
    lo.add_argument("--no-current", action="store_true", help="cache only; keep current.json as it is")
    args = parser.parse_args()
    {"init": init, "latest": latest, "load": load}[args.cmd](args)


if __name__ == "__main__":
    main()
