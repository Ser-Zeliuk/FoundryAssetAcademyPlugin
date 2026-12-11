#!/usr/bin/env python3
"""Turn the slide index Sheet (xlsx export) into index_snapshot.json.

    # 1. tool call (not a shell command), with the ID in config/index_sheet_id.txt:
    #    download_file_content(fileId=<id>, exportMimeType=
    #      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    # 2. save the result to a file (claude.ai spills it to /mnt/user-data/tool_results), then:
    python3 scripts/index_sync.py --from-toolresult .ftb/index_download.json
    python3 scripts/index_sync.py --from-xlsx index.xlsx --out data/index_snapshot.json

Never read the Sheet with read_file_content (silently truncates) or export it as
csv (first tab only). The canary row must be the last row of the Slides tab.

Exit codes: 0 ok, 1 check failed (canary missing, duplicate keys), 2 bad input.
"""

import argparse
import os
import sys

from ftb_common import (CANARY_ID, EXIT_BAD_INPUT, EXIT_CHECK_FAILED, SLIDE_LIST_FIELDS, TAB_COLUMNS,
                        decode_download, fail, newest_spill, now_iso, read_config, work_dir, write_json)
from xlsx_io import read_xlsx, records

REQUIRED_SLIDE_COLUMNS = ["slide_id", "master_object_id", "title", "status", "level"]


def build_snapshot(tabs, source):
    """tabs: {name: [[cells]]} -> (snapshot dict, problems list)."""
    problems = []
    if "Slides" not in tabs:
        fail(EXIT_BAD_INPUT, f"no Slides tab; tabs present: {sorted(tabs)}")
    header = [str(h).strip() for h in (tabs["Slides"][0] if tabs["Slides"] else [])]
    missing = [c for c in REQUIRED_SLIDE_COLUMNS if c not in header]
    if missing:
        fail(EXIT_BAD_INPUT, f"Slides tab is missing columns: {missing}")
    for name in TAB_COLUMNS:
        if name not in tabs:
            problems.append(f"tab '{name}' missing")

    slide_rows = records(tabs["Slides"])
    canary_ok = bool(slide_rows) and str(slide_rows[-1].get("slide_id")) == CANARY_ID
    if not canary_ok:
        problems.append("canary row is not the last row of Slides: the export was truncated or the row was moved")
    slides = [r for r in slide_rows if str(r.get("slide_id")) != CANARY_ID]

    lists = {}
    for row in records(tabs.get("Slide lists", [])):
        sid, field, value = str(row.get("slide_id", "")), row.get("field", ""), row.get("value", "")
        if sid and field in SLIDE_LIST_FIELDS and str(value).strip():
            lists.setdefault(sid, {}).setdefault(field, []).append(str(value).strip())
    seen_ids, seen_objects = set(), set()
    for row in slides:
        sid, oid = str(row.get("slide_id", "")), str(row.get("master_object_id", ""))
        if not sid:
            problems.append(f"slide without slide_id (master_object_id {oid or '?'})")
        if sid in seen_ids:
            problems.append(f"duplicate slide_id {sid}")
        if oid and oid in seen_objects:
            problems.append(f"duplicate master_object_id {oid}")
        seen_ids.add(sid)
        seen_objects.add(oid)
        for field in SLIDE_LIST_FIELDS:
            row[field] = lists.get(sid, {}).get(field, [])

    synonyms = {}
    for row in records(tabs.get("Topic synonyms", [])):
        if row.get("topic_id") and row.get("synonym"):
            synonyms.setdefault(row["topic_id"], []).append(str(row["synonym"]))
    topics = [dict(row, synonyms=synonyms.get(row.get("topic_id"), []))
              for row in records(tabs.get("Topics", [])) if row.get("topic_id")]
    thresholds = {str(r["key"]): r.get("value") for r in records(tabs.get("Thresholds", [])) if r.get("key")}

    snap = {
        "schema": 1,
        "synced_at": now_iso(),
        "source": source,
        "sheet_id": read_config("index_sheet_id.txt"),
        "canary_ok": canary_ok,
        "slides": slides,
        "sources": records(tabs.get("Sources", [])),
        "modules": records(tabs.get("Modules", [])),
        "topics": topics,
        "client_registry": [r for r in records(tabs.get("Client registry", [])) if r.get("term")],
        "thresholds": thresholds,
        "build_log": records(tabs.get("Build log", [])),
    }
    snap["counts"] = {key: len(snap[key]) for key in
                      ("slides", "sources", "modules", "topics", "client_registry", "build_log")}
    return snap, problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-xlsx", help="a workbook on disk")
    parser.add_argument("--from-toolresult", help="a saved download_file_content result (default: newest spill)")
    parser.add_argument("--out", help="output path (default: .ftb/index_snapshot.json)")
    args = parser.parse_args()

    if args.from_xlsx:
        source = args.from_xlsx
        with open(args.from_xlsx, "rb") as fh:
            blob = fh.read()
    else:
        source = args.from_toolresult or newest_spill("download_file_content")
        if not source:
            fail(EXIT_BAD_INPUT, "no xlsx given and no spilled download_file_content result found. "
                                 "Call download_file_content with the xlsx exportMimeType and pass --from-toolresult")
        blob = decode_download(source)

    snap, problems = build_snapshot(read_xlsx(blob), os.path.basename(source))
    for problem in problems:
        print(f"PROBLEM: {problem}")
    if not snap["canary_ok"] or any(p.startswith("duplicate") for p in problems):
        print("Snapshot NOT written.")
        sys.exit(EXIT_CHECK_FAILED)

    out = args.out or os.path.join(work_dir(), "index_snapshot.json")
    write_json(out, snap)
    statuses = {}
    for row in snap["slides"]:
        statuses[row.get("status") or "(blank)"] = statuses.get(row.get("status") or "(blank)", 0) + 1
    print(f"snapshot: {out}")
    print("counts: " + ", ".join(f"{k} {v}" for k, v in snap["counts"].items()))
    print("status: " + ", ".join(f"{k} {v}" for k, v in sorted(statuses.items())))
    unchecked = sum(1 for r in snap["slides"] if not str(r.get("client_refs_checked") or "").strip())
    if unchecked:
        print(f"NOTE: client_refs_checked blank on {unchecked}/{len(snap['slides'])} slides. "
              "Blank means unchecked, not clean.")
    print("canary: ok")


if __name__ == "__main__":
    main()
