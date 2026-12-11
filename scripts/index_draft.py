#!/usr/bin/env python3
"""Write the slide index workbook from an extract plus Claude-drafted fields.

    python3 scripts/index_draft.py --extract .ftb/extract/extract.json \
        --drafts .ftb/extract/drafts.json [--existing .ftb/index_snapshot.json] \
        --out .ftb/extract/Foundry_Slide_Index.xlsx

drafts.json: {"slides": [{"master_object_id": "...", "slide_id": "PIP-014", "summary": "...",
               "topics": [...], "modules": [...], ...,
               "client_refs_found": [{"term": "Jane Doe", "kind": "person", "client": "BSCI",
                                      "where": "picture"}]}],
               "topics": [{"topic_id", "module_id", "label", "synonyms": [...]}], "sources": [...]}

Client references: a slide is marked client_refs=yes with its client_terms when the
registry scan or Claude (client_refs_found, text or screenshots) finds any. Blank
means unchecked; only a reviewer sets "no" after sanitising. Terms Claude found that
are not in the registry are added to the Client registry tab, marked as proposed.

Rules: every new row is status draft (only a named reviewer sets valid, I-4);
review fields stay blank (blank means unchecked); rows already in --existing
keep their reviewed values and are matched on master_object_id (I-6); rows whose
slide left the master become retired. The canary row is written last.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import json

from ftb_common import (CANARY_ID, DEFAULT_MODULES, DEFAULT_THRESHOLDS, EXIT_BAD_INPUT, LEVELS, SEED_REGISTRY,
                        SLIDE_COLUMNS, SLIDE_LIST_FIELDS, SLIDE_TYPES, TAB_COLUMNS, TEMPLATE_KINDS, atomic_write,
                        fail, load_json_loose, today)
from xlsx_io import write_xlsx

ENUMS = {
    "level": LEVELS,
    "slide_type": SLIDE_TYPES,
    "depth": ["core", "bonus", "backup"],
    "variant": ["presenter", "reference"],
    "shelf_life": ["stable", "volatile"],
    "origin": ["Unit8", "Cre-derived", "Palantir docs"],
    "template_kind": TEMPLATE_KINDS,
    "generated": ["yes", "no"],
    "domain_specific": ["yes", "no"],
}


def clean_draft(draft, warnings):
    out = {}
    for key, value in draft.items():
        if key in SLIDE_LIST_FIELDS:
            out[key] = [str(v).strip() for v in (value if isinstance(value, list) else [value]) if str(v).strip()]
        elif key in SLIDE_COLUMNS:
            if key in ENUMS and value not in ("", None) and str(value) not in ENUMS[key]:
                warnings.append(f"{draft.get('master_object_id')}: {key}={value!r} not in {ENUMS[key]}, left blank")
                continue
            out[key] = value
    if str(out.get("client_refs", "")).lower() == "no":
        out.pop("client_refs")
        warnings.append(f"{draft.get('master_object_id')}: client_refs=no ignored; only a reviewer clears it")
    if out.pop("status", None) not in (None, "", "draft"):
        warnings.append(f"{draft.get('master_object_id')}: status ignored; new rows are draft (rule I-4)")
    for key in ("last_validated", "validated_by", "client_refs_checked", "client_refs_reviewer",
                "screenshots_checked"):
        if out.pop(key, None):
            warnings.append(f"{draft.get('master_object_id')}: {key} ignored; review fields are set by people")
    return out


def default_minutes(slide_type):
    table = {key[len("minutes_"):]: value for key, value, _ in DEFAULT_THRESHOLDS if key.startswith("minutes_")}
    return table.get(slide_type or "concept", 3)


def found_terms(slide, found):
    terms = {h["term"] for h in slide["registry_hits"]} | {str(f["term"]) for f in found if f.get("term")}
    where = sorted({f"{h['term']} ({h['surface']})" for h in slide["registry_hits"]}
                   | {f"{f['term']} ({f.get('where', 'claude')})" for f in found if f.get("term")})
    return terms, where


def mark_client_refs(row, slide, found):
    """Union newly found client terms into the row; any term marks client_refs=yes."""
    terms, where = found_terms(slide, found)
    new = terms - set(row.get("client_terms") or [])
    if new:
        row["client_terms"] = sorted(set(row.get("client_terms") or []) | terms)
        row["client_refs"] = "yes"
        row["notes"] = "; ".join(filter(None, [row.get("notes"), f"client refs {today()}: " + ", ".join(where)]))
    return bool(new)


def new_row(slide, draft):
    row = {column: "" for column in SLIDE_COLUMNS}
    row.update({field: [] for field in SLIDE_LIST_FIELDS})
    row.update(draft)
    row["master_object_id"] = slide["master_object_id"]
    row["notes_tag"] = slide["notes_tag"]
    row["slide_id"] = row.get("slide_id") or slide["notes_tag"] or f"TMP-{slide['position']:03d}"
    row["title"] = row.get("title") or slide["title"]
    row["status"] = "draft"
    kinds = {m["kind"] for m in slide["markers"]}
    if "backup" in kinds and not row.get("depth"):
        row["depth"] = "backup"
    row["depth"] = row.get("depth") or "core"
    if "used" in kinds and not row["used_in"]:
        row["used_in"] = ["BSCI-2026-12"]
    row["placeholders"] = sorted(set(row["placeholders"]) | set(slide["placeholders"]))
    row["contains_screenshots"] = row.get("contains_screenshots") or ("yes" if slide["images"] else "no")
    row["generated"] = row.get("generated") or ("yes" if row.get("template_kind") else "no")
    if row["est_minutes"] in ("", None) and row["generated"] != "yes":
        row["est_minutes"] = default_minutes(row.get("slide_type"))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extract", required=True)
    parser.add_argument("--drafts", help="Claude-drafted fields (optional: without it rows carry extract facts only)")
    parser.add_argument("--existing", help="current snapshot, to keep reviewed rows and config tabs")
    parser.add_argument("--out", required=True, help="xlsx output path")
    args = parser.parse_args()

    extract = load_json_loose(args.extract)
    drafts = load_json_loose(args.drafts) if args.drafts else {}
    existing = {}
    if args.existing:
        with open(args.existing, encoding="utf-8") as fh:
            existing = json.load(fh)

    warnings = []
    by_object = {d["master_object_id"]: clean_draft(d, warnings)
                 for d in drafts.get("slides", []) if d.get("master_object_id")}
    found_by_object = {d["master_object_id"]: d.get("client_refs_found") or []
                       for d in drafts.get("slides", []) if d.get("master_object_id")}
    old_rows = {r["master_object_id"]: r for r in existing.get("slides", []) if r.get("master_object_id")}

    rows, kept, added, reflagged = [], 0, 0, []
    for slide in extract["slides"]:
        old = old_rows.pop(slide["master_object_id"], None)
        found = found_by_object.get(slide["master_object_id"], [])
        if old:
            row = dict(old, position=slide["position"], hidden="yes" if slide["hidden"] else "no")
            if mark_client_refs(row, slide, found):
                reflagged.append(row["slide_id"])
            kept += 1
        else:
            row = new_row(slide, by_object.get(slide["master_object_id"], {}))
            row["position"] = slide["position"]
            row["hidden"] = "yes" if slide["hidden"] else "no"
            mark_client_refs(row, slide, found)
            added += 1
        rows.append(row)
    for old in old_rows.values():
        rows.append(dict(old, status="retired", position="",
                         notes="; ".join(filter(None, [old.get("notes"), f"retired {today()}: not in master"]))))

    ids = [r["slide_id"] for r in rows]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        fail(EXIT_BAD_INPUT, f"duplicate slide_id values: {duplicates}")

    canary = {column: "" for column in SLIDE_COLUMNS}
    canary.update(slide_id=CANARY_ID, title="canary: must stay the last row", status="retired")
    lists = [[r["slide_id"], field, value] for r in rows for field in SLIDE_LIST_FIELDS for value in r.get(field, [])]

    topics = existing.get("topics") or drafts.get("topics", [])
    registry = list(existing.get("client_registry") or
                    [{"term": t, "kind": k, "client": c, "added": str(today())} for t, k, c in SEED_REGISTRY])
    known = {str(r["term"]).lower() for r in registry}
    proposed = []
    for found in found_by_object.values():
        for f in found:
            term = str(f.get("term") or "").strip()
            if term and term.lower() not in known:
                known.add(term.lower())
                proposed.append(term)
                registry.append({"term": term, "kind": f.get("kind", ""), "client": f.get("client", ""),
                                 "added": str(today()), "note": "proposed by /extract: confirm or delete"})
    tabs = [
        ("Slides", SLIDE_COLUMNS, rows + [canary]),
        ("Slide lists", TAB_COLUMNS["Slide lists"], lists),
        ("Sources", TAB_COLUMNS["Sources"], existing.get("sources") or drafts.get("sources", [])),
        ("Modules", TAB_COLUMNS["Modules"], existing.get("modules") or
         [{"module_id": m, "name": n, "status": "active"} for m, n in DEFAULT_MODULES]),
        ("Topics", TAB_COLUMNS["Topics"], topics),
        ("Topic synonyms", TAB_COLUMNS["Topic synonyms"],
         [[t["topic_id"], s] for t in topics for s in t.get("synonyms", [])]),
        ("Client registry", TAB_COLUMNS["Client registry"], registry),
        ("Thresholds", TAB_COLUMNS["Thresholds"],
         [[k, existing.get("thresholds", {}).get(k, v), note] for k, v, note in DEFAULT_THRESHOLDS]),
        ("Build log", TAB_COLUMNS["Build log"], existing.get("build_log", [])),
    ]
    atomic_write(args.out, write_xlsx(tabs))
    for warning in warnings:
        print(f"WARN: {warning}")
    retired = sum(1 for r in rows if r.get("status") == "retired")
    undrafted = sum(1 for r in rows if not r.get("summary"))
    print(f"rows: {len(rows)} (kept {kept}, new {added}, retired {retired}), list values {len(lists)}, "
          f"topics {len(topics)}")
    if undrafted:
        print(f"NOTE: {undrafted} rows have no summary yet")
    flagged = sum(1 for r in rows if r.get("client_refs") == "yes")
    print(f"client refs: {flagged} slides marked client_refs=yes, {len(proposed)} new registry terms proposed"
          + (f": {', '.join(proposed)}" if proposed else ""))
    if reflagged:
        print(f"WARN: client terms newly found on reviewed rows: {', '.join(reflagged)}")
    if extract.get("deck_hits"):
        print(f"WARN: {len(extract['deck_hits'])} client terms on layouts/masters: they reach every slide using them")
    print(f"index workbook: {args.out}")


if __name__ == "__main__":
    main()
