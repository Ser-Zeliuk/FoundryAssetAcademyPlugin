#!/usr/bin/env python3
"""Make the next index version: re-index only what changed, fix fields, or roll back.

    # after copy_file(master -> Releases, "Foundry Master v004") and slides_extract.py on a read of that copy:
    python3 scripts/reindex.py diff --extract .ftb/reindex/extract.json --out .ftb/reindex/changes.json
    # Claude drafts fields for the added and edited slides only -> drafts.json, then:
    python3 scripts/reindex.py write --extract .ftb/reindex/extract.json --changes .ftb/reindex/changes.json \
        --drafts .ftb/reindex/drafts.json --release-copy .ftb/reindex/release_copy.json \
        --master-meta .ftb/master_meta.json --by "Serhii Zeliuk"
    # field fixes without a deck change (summary, level, topics, registry, thresholds):
    python3 scripts/reindex.py edit --edits .ftb/reindex/edits.json --by "Serhii Zeliuk"
    # roll back: a new version with the content of an older one
    python3 scripts/reindex.py revert --to .ftb/index/index_v002.json --by "Serhii Zeliuk"

Every command reads the current version (.ftb/index/current.json, or --index) and
writes version N+1 to .ftb/reindex/index_vNNN.json plus a readable report
.ftb/reindex/index_vNNN.md (what changed, then the whole index). Nothing goes to
Drive here: publishing (upload, lock) is the skill's step, after the maintainer
has read the report. Each command validates the new version in memory and writes
nothing when it is invalid.

`diff` compares each slide's content_hash with the index, keyed on master_object_id
(falling back to the [[PIP-014]] notes tag when a slide got a new object ID):
  added      new slide                          -> Claude drafts its entry
  edited     same slide, different fingerprint   -> Claude updates its entry
  removed    slide gone from the master          -> status retired (entry kept)
  moved      same fingerprint, new position      -> order only
  unchanged  nothing to do
The first run on the empty version 0 reports every slide as added (the baseline).
`write` needs the extract to come from the release copy, not the live master, so
the new version describes exactly that frozen deck.

drafts.json: {"slides": [{"master_object_id": "g2f4a…", "slide_id": "ONT-007", "summary": "…",
               "topics": [...], ..., "screenshots_checked": true,
               "client_refs_found": [{"term": "Jane Roe", "kind": "person", "client": "BSCI",
                                      "where": "picture"}]}],
              "topics": [{"topic_id": "...", "module_id": "M2", "label": "...", "synonyms": [...]}]}
For edited slides only the fields that should change are needed.

edits.json: {"note": "why", "slides": {"ONT-007": {"level": "intermediate"}},
             "topics": [{"topic_id": ..., ...}]            (added, or replaced by topic_id),
             "modules": [{"module_id": ..., ...}]          (added, or replaced by module_id),
             "client_registry": {"add": [{"term": ..., "kind": ..., "client": ...}], "remove": ["term"]},
             "thresholds": {"level_above_max_pct": 20}}

Exit codes: 0 ok (or nothing to do), 1 the new version would be invalid, 2 bad input.
"""

import argparse
import os
import sys

from ftb_common import (DEFAULT_THRESHOLDS, EXIT_BAD_INPUT, EXIT_CHECK_FAILED, SEED_REGISTRY, SLIDE_FIELDS,
                        atomic_write, fail, index_document, index_file, load_index, load_json_loose, normalise_row,
                        now_iso, today, validate_index, work_dir, write_index, write_json)
from render_index import render

COMPUTED = {"master_object_id", "notes_tag", "content_hash", "client_refs", "contains_screenshots", "placeholders",
            "hidden", "indexed_at", "retired_at", "last_validated", "validated_by", "used_in"}
QUIET_FIELDS = {"content_hash", "indexed_at", "last_validated", "validated_by", "master_object_id"}


def diff(snap, extract):
    live = [r for r in snap["slides"] if r["status"] != "retired"]
    by_object = {r["master_object_id"]: r for r in live}
    by_tag = {r["notes_tag"]: r for r in live if r["notes_tag"]}
    extracted_objects = {s["master_object_id"] for s in extract["slides"]}
    old_position = {sid: i for i, sid in enumerate(snap["order"], 1)}
    changes = {"added": [], "edited": [], "removed": [], "moved": [], "unchanged": 0}
    matched = set()
    for slide in extract["slides"]:
        row = by_object.get(slide["master_object_id"])
        rekeyed = False
        if row is None and slide["notes_tag"] in by_tag:
            candidate = by_tag[slide["notes_tag"]]
            if candidate["master_object_id"] not in extracted_objects:
                row, rekeyed = candidate, True
        if row is None:
            changes["added"].append({"master_object_id": slide["master_object_id"], "position": slide["position"],
                                     "title": slide["title"]})
            continue
        matched.add(row["slide_id"])
        if rekeyed or row["content_hash"] != slide["content_hash"]:
            changes["edited"].append({"slide_id": row["slide_id"], "master_object_id": slide["master_object_id"],
                                      "position": slide["position"], "title": slide["title"],
                                      "rekeyed_from": row["master_object_id"] if rekeyed else ""})
        elif old_position.get(row["slide_id"]) != slide["position"]:
            changes["moved"].append({"slide_id": row["slide_id"], "from": old_position.get(row["slide_id"]),
                                     "to": slide["position"]})
        else:
            changes["unchanged"] += 1
    for row in live:
        if row["slide_id"] not in matched:
            changes["removed"].append({"slide_id": row["slide_id"], "master_object_id": row["master_object_id"],
                                       "title": row["title"]})
    return changes


def computed_fields(row, slide, found, date):
    terms = {h["term"] for h in slide["registry_hits"]} | {str(f["term"]) for f in found if f.get("term")}
    row.update(master_object_id=slide["master_object_id"], notes_tag=slide["notes_tag"] or row.get("notes_tag", ""),
               content_hash=slide["content_hash"], client_refs=sorted(terms),
               contains_screenshots=bool(slide["images"]), placeholders=sorted(slide["placeholders"]),
               hidden=bool(slide["hidden"]), indexed_at=date)
    if not row.get("title"):
        row["title"] = slide["title"]
    if row.get("template_kind"):
        row["generated"] = True
    if row.get("est_minutes") in ("", None) and not row.get("generated"):
        row["est_minutes"] = DEFAULT_THRESHOLDS.get(f"minutes_{row.get('slide_type') or 'concept'}", 3)
    if not row["contains_screenshots"]:
        row["screenshots_checked"] = ""
    return row


def apply_draft(row, draft, date, warnings):
    for key, value in draft.items():
        if key == "screenshots_checked":
            row[key] = f"{date} (claude)" if value is True else value
        elif key in SLIDE_FIELDS and key not in COMPUTED and key != "slide_id":
            row[key] = value
        elif key in COMPUTED and key not in ("master_object_id",):
            warnings.append(f"{draft.get('master_object_id') or row.get('slide_id')}: {key} is computed, "
                            "value ignored")
    return row


def next_version(snap, kind, by, **fields):
    """The skeleton of version N+1: everything from N, with the history fields moved on."""
    new = {k: v for k, v in snap.items() if k not in ("path", "hash")}
    new.update(version=snap["version"] + 1, kind=kind, created_at=now_iso(), created_by=by,
               parent_version=snap["version"], parent_hash=snap["hash"], **fields)
    new["slides"] = [dict(r) for r in snap["slides"]]
    return new


def finish(new):
    """Positions from the order, then validate; exits without writing when invalid."""
    position = {sid: i for i, sid in enumerate(new["order"], 1)}
    for row in new["slides"]:
        row["position"] = position.get(row["slide_id"], "")
    new["slides"].sort(key=lambda r: (r["position"] == "", r["position"] or 0, r["slide_id"]))
    problems = validate_index(new)
    if problems:
        for problem in problems:
            print(f"INVALID: {problem}")
        print("Nothing written: fix the input and re-run.")
        sys.exit(EXIT_CHECK_FAILED)
    return new


def write(snap, extract, changes, drafts, by, release_copy, master_meta):
    date = str(today())
    warnings = []
    release_id = release_copy.get("id") or release_copy.get("fileId") or ""
    if not release_id or release_id != extract["presentation"].get("presentationId"):
        fail(EXIT_BAD_INPUT, f"the extract is from {extract['presentation'].get('presentationId')}, not the release "
                             f"copy {release_id or '?'}: read the copy, not the live master")
    if release_id == snap["master_deck_id"]:
        fail(EXIT_BAD_INPUT, "the release copy is the live master: copy_file the master into Releases first")
    slides_by_object = {s["master_object_id"]: s for s in extract["slides"]}
    draft_by_object = {d["master_object_id"]: d for d in drafts.get("slides", []) if d.get("master_object_id")}
    releases = list(snap.get("releases", []))
    if (snap.get("release") or {}).get("deck_id"):
        releases.append({"version": snap["version"], **snap["release"]})
    new = next_version(snap, "reindex", by,
                       master_modified=(master_meta or {}).get("modifiedTime", ""),
                       master_revision=extract["presentation"].get("revisionId", ""),
                       release={"deck_id": release_id, "title": release_copy.get("title", "")},
                       releases=releases)
    rows = {r["slide_id"]: r for r in new["slides"]}
    used_ids = set(rows)

    def new_id(slide, draft):
        candidate = draft.get("slide_id") or slide["notes_tag"]
        if candidate and candidate not in used_ids:
            return candidate
        n = 1
        while f"TMP-{n:03d}" in used_ids:
            n += 1
        warnings.append(f"{slide['master_object_id']}: no usable slide_id in the draft, using TMP-{n:03d}")
        return f"TMP-{n:03d}"

    added_ids, edited_ids = [], []
    for entry in changes["added"]:
        slide = slides_by_object[entry["master_object_id"]]
        draft = draft_by_object.get(slide["master_object_id"])
        if draft is None:
            fail(EXIT_BAD_INPUT, f"no draft for added slide {slide['master_object_id']} ({slide['title'][:40]})")
        sid = new_id(slide, draft)
        used_ids.add(sid)
        row = normalise_row({"slide_id": sid, "status": "valid", "depth": "core"})
        apply_draft(row, draft, date, warnings)
        computed_fields(row, slide, draft.get("client_refs_found") or [], date)
        row.update(last_validated=date, validated_by=by)
        rows[sid] = normalise_row(row)
        added_ids.append(sid)
    for entry in changes["edited"]:
        slide = slides_by_object[entry["master_object_id"]]
        draft = draft_by_object.get(slide["master_object_id"]) or draft_by_object.get(entry.get("rekeyed_from")) or {}
        if not draft:
            warnings.append(f"{entry['slide_id']}: edited but no draft; only fingerprint and computed fields updated")
        row = apply_draft(rows[entry["slide_id"]], draft, date, warnings)
        computed_fields(row, slide, draft.get("client_refs_found") or [], date)
        row.update(last_validated=date, validated_by=by, status=draft.get("status", "valid"))
        rows[entry["slide_id"]] = normalise_row(row)
        edited_ids.append(entry["slide_id"])
    for entry in changes["removed"]:
        rows[entry["slide_id"]].update(status="retired", retired_at=date)

    object_to_id = {r["master_object_id"]: sid for sid, r in rows.items() if r["status"] != "retired"}
    new["order"] = [object_to_id[s["master_object_id"]] for s in extract["slides"]
                    if s["master_object_id"] in object_to_id]
    new["slides"] = list(rows.values())

    registry = list(new["client_registry"]) or [{"term": t, "kind": k, "client": c, "added": date}
                                                for t, k, c in SEED_REGISTRY]
    known = {str(r["term"]).lower() for r in registry}
    proposed = []
    for draft in drafts.get("slides", []):
        for f in draft.get("client_refs_found") or []:
            term = str(f.get("term") or "").strip()
            if term and term.lower() not in known:
                known.add(term.lower())
                proposed.append(term)
                registry.append({"term": term, "kind": f.get("kind", ""), "client": f.get("client", ""),
                                 "added": date, "note": "found by /reindex"})
    new["client_registry"] = registry
    topics = list(new["topics"])
    topic_ids = {t["topic_id"] for t in topics}
    for topic in drafts.get("topics", []):
        if topic.get("topic_id") and topic["topic_id"] not in topic_ids:
            topics.append({"topic_id": topic["topic_id"], "module_id": topic.get("module_id", ""),
                           "label": topic.get("label", ""), "synonyms": topic.get("synonyms", [])})
            topic_ids.add(topic["topic_id"])
    new["topics"] = topics
    new["changes"] = {"added": added_ids, "edited": edited_ids,
                      "removed": [e["slide_id"] for e in changes["removed"]],
                      "moved": len(changes["moved"]), "unchanged": changes["unchanged"],
                      "proposed_terms": proposed}
    return finish(new), warnings


def by_key(items, key):
    return {str(item.get(key)): item for item in items}


def edit(snap, edits, by):
    warnings = []
    new = next_version(snap, "edit", by)
    rows = {r["slide_id"]: r for r in new["slides"]}
    date = str(today())
    edited = []
    for sid, fields in (edits.get("slides") or {}).items():
        if sid not in rows:
            fail(EXIT_BAD_INPUT, f"edits.json: no slide {sid} in version {snap['version']}")
        apply_draft(rows[sid], fields, date, warnings)
        rows[sid].update(normalise_row(rows[sid]), last_validated=date, validated_by=by)
        edited.append(sid)
    for key, id_key in (("topics", "topic_id"), ("modules", "module_id")):
        merged = by_key(new[key], id_key)
        for item in edits.get(key) or []:
            merged[str(item[id_key])] = dict(merged.get(str(item[id_key]), {}), **item)
        new[key] = list(merged.values())
    registry = edits.get("client_registry") or {}
    remove = {str(t).lower() for t in registry.get("remove", [])}
    new["client_registry"] = [r for r in new["client_registry"] if str(r["term"]).lower() not in remove]
    known = {str(r["term"]).lower() for r in new["client_registry"]}
    new["client_registry"] += [dict(r, added=r.get("added") or date) for r in registry.get("add", [])
                               if str(r["term"]).lower() not in known]
    new["thresholds"] = dict(new["thresholds"], **(edits.get("thresholds") or {}))
    new["changes"] = {"edited": edited, "note": edits.get("note", "")}
    return finish(new), warnings


def revert(snap, target, by):
    if target["version"] >= snap["version"]:
        fail(EXIT_BAD_INPUT, f"version {target['version']} is not older than the current {snap['version']}")
    content = {k: v for k, v in target.items() if k not in ("path", "hash", "version", "kind", "created_at",
                                                              "created_by", "parent_version", "parent_hash",
                                                              "changes", "releases")}
    releases = list(snap.get("releases", []))
    if (snap.get("release") or {}).get("deck_id"):
        releases.append({"version": snap["version"], **snap["release"]})
    new = next_version(snap, "revert", by, releases=releases, **content)
    new["slides"] = [dict(r) for r in target["slides"]]
    new["changes"] = {"reverted_to": target["version"]}
    return finish(new), []


def field_diff(old, new):
    return [f"`{field}`: {old.get(field) or '—'} → {new.get(field) or '—'}" for field in SLIDE_FIELDS
            if field not in QUIET_FIELDS and old.get(field) != new.get(field)]


def config_diff(old, new):
    lines = []
    for key, id_key in (("topics", "topic_id"), ("modules", "module_id"), ("client_registry", "term")):
        before, after = by_key(old.get(key, []), id_key), by_key(new.get(key, []), id_key)
        for name in sorted(set(after) - set(before)):
            lines.append(f"{key}: added `{name}`")
        for name in sorted(set(before) - set(after)):
            lines.append(f"{key}: removed `{name}`")
        for name in sorted(set(before) & set(after)):
            if before[name] != after[name]:
                lines.append(f"{key}: changed `{name}`")
    for name in sorted(set(old.get("thresholds", {})) | set(new.get("thresholds", {}))):
        if old["thresholds"].get(name) != new["thresholds"].get(name):
            lines.append(f"thresholds: `{name}` {old['thresholds'].get(name)} → {new['thresholds'].get(name)}")
    return lines


def report(old, new):
    """The readable record of a version: what changed against its parent, then the whole index."""
    before, after = {r["slide_id"]: r for r in old["slides"]}, {r["slide_id"]: r for r in new["slides"]}
    added = [sid for sid in after if sid not in before]
    retired = [sid for sid in after if sid in before and after[sid]["status"] == "retired"
               and before[sid]["status"] != "retired"]
    edited = [sid for sid in after if sid in before and sid not in retired
              and any(after[sid][f] != before[sid][f] for f in SLIDE_FIELDS if f not in ("indexed_at", "validated_by",
                                                                                         "last_validated"))]
    moved = (new.get("changes") or {}).get("moved", 0)
    release = new.get("release") or {}
    title = f"Slide index v{new['version']:03d}"
    out = [f"# {title}", "",
           f"{new['kind'].capitalize()} by {new['created_by']}, {new['created_at']}. "
           f"Previous version: v{old['version']:03d}."
           + (f" Content of v{new['changes']['reverted_to']:03d} restored."
              if new["kind"] == "revert" else ""), "",
           f"Release deck: [{release.get('title') or release.get('deck_id')}]"
           f"(https://docs.google.com/presentation/d/{release.get('deck_id')}/edit)"
           + (" (new frozen copy of the master)" if release != (old.get("release") or {}) else " (unchanged)"),
           ""]
    if (new.get("changes") or {}).get("note"):
        out += [f"Note: {new['changes']['note']}", ""]
    out += ["## What changed", "",
            f"{len(added)} added, {len(edited)} edited, {len(retired)} retired, {moved} only moved.", ""]
    if added:
        out += ["### Added", "", "| slide | title | level | type | topics | client refs |", "|---|---|---|---|---|---|"]
        out += [f"| `{sid}` | {after[sid]['title']} | {after[sid]['level']} | {after[sid]['slide_type']} | "
                f"{', '.join(after[sid]['topics'])} | {', '.join(after[sid]['client_refs']) or '—'} |"
                for sid in added] + [""]
    if edited:
        out += ["### Edited", ""]
        out += [f"- `{sid}` {after[sid]['title']}: "
                + "; ".join(field_diff(before[sid], after[sid]) or ["slide text changed, index fields unchanged"])
                for sid in edited] + [""]
    if retired:
        out += ["### Retired (gone from the master)", ""]
        out += [f"- `{sid}` {before[sid]['title']}" for sid in retired] + [""]
    flagged = sorted(sid for sid in added + edited if after[sid]["client_refs"])
    if flagged:
        out += ["### Client references (blocked for other clients until sanitised in the master)", ""]
        out += [f"- `{sid}`: {', '.join(after[sid]['client_refs'])}" for sid in flagged] + [""]
    config = config_diff(old, new)
    if config:
        out += ["### Settings", ""] + [f"- {line}" for line in config] + [""]
    out += ["---", "", render(new)]
    return title, "\n".join(out) + "\n"


def save(old, new, warnings):
    doc = index_document(new)
    out_dir = work_dir("reindex")
    json_path = os.path.join(out_dir, index_file(new["version"]))
    md_path = os.path.join(out_dir, index_file(new["version"]).replace(".json", ".md"))
    title, text = report(old, new)
    write_index(json_path, doc)
    atomic_write(md_path, text)
    for warning in warnings:
        print(f"WARN: {warning}")
    changes = new.get("changes") or {}
    print(f"{title} ({new['kind']}): " + ", ".join(f"{k} {len(v) if isinstance(v, list) else v}"
                                                   for k, v in changes.items() if k != "note"))
    print(f"new version: {json_path} (hash {doc['hash']})")
    print(f"report: {md_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff")
    d.add_argument("--extract", required=True)
    d.add_argument("--out", required=True)
    w = sub.add_parser("write")
    w.add_argument("--extract", required=True)
    w.add_argument("--changes", required=True)
    w.add_argument("--drafts", required=True)
    w.add_argument("--release-copy", required=True, help="saved copy_file result of the release copy")
    w.add_argument("--master-meta", help="saved get_file_metadata of the master (records modifiedTime)")
    e = sub.add_parser("edit")
    e.add_argument("--edits", required=True)
    r = sub.add_parser("revert")
    r.add_argument("--to", required=True, help="the older version's file (index_store.py load --no-current)")
    for p in (w, e, r):
        p.add_argument("--by", required=True, help="maintainer making the version")
    for p in (d, w, e, r):
        p.add_argument("--index", help="current version (default .ftb/index/current.json)")
    args = parser.parse_args()

    snap = load_index(args.index)
    if args.cmd == "edit":
        save(snap, *edit(snap, load_json_loose(args.edits), args.by))
        return
    if args.cmd == "revert":
        save(snap, *revert(snap, load_index(args.to), args.by))
        return

    extract = load_json_loose(args.extract)
    if args.cmd == "diff":
        changes = diff(snap, extract)
        write_json(args.out, changes)
        print(f"against index v{snap['version']:03d}: added {len(changes['added'])}, edited {len(changes['edited'])}, "
              f"removed {len(changes['removed'])}, moved {len(changes['moved'])}, unchanged {changes['unchanged']}")
        for key in ("added", "edited", "removed"):
            for entry in changes[key]:
                print(f"  {key:8} {entry.get('slide_id', '') or entry['master_object_id']:14} "
                      f"{entry['title'][:60]}")
        if not (changes["added"] or changes["edited"] or changes["removed"] or changes["moved"]):
            print("index is up to date: nothing to re-index")
        print(f"changes: {args.out}")
        return

    new, warnings = write(snap, extract, load_json_loose(args.changes), load_json_loose(args.drafts), args.by,
                          load_json_loose(args.release_copy),
                          load_json_loose(args.master_meta) if args.master_meta else None)
    save(snap, new, warnings)


if __name__ == "__main__":
    main()
