#!/usr/bin/env python3
"""Turn an approved plan into one guarded Slides batchUpdate per day deck.

    # before any copy exists, with the index version the plan was made from:
    python3 scripts/build_requests.py precheck --plan plan.json --index .ftb/index/index_v003.json
    # after each copy_file(<release deck>) call (save its result):
    python3 scripts/build_requests.py record-copy --plan plan.json --state build_state.json \
        --day 1 --copy-result .ftb/<t>/copy_day1.json [--folder-id <01_Builds/vN id>]
    # after a fresh read of that copy with the text-extraction mask (chunks allowed, in deck order):
    python3 scripts/build_requests.py requests --plan plan.json --state build_state.json --day 1 \
        --copy-read .ftb/<t>/copy_day1_*.json --index .ftb/index/index_v003.json --out .ftb/<t>/batch_day1.json

Day decks are copies of the plan's release deck, the frozen copy of the master
that its index version describes; edits in the live master never reach a build.

Guards (exit 3, nothing written): the master's or any release deck's ID (D-1); a
presentation ID that copy_file did not return in this build; an unapproved or
edited-after-approval plan; an index other than the version the plan was made
from; a planned slide whose fingerprint in the copy differs from the index (the
release deck was edited after publishing); planned slides missing from the copy.
Changes to slides the plan does not use don't matter: they are deleted anyway.

Request order: duplicateObject (agenda/divider templates) -> updateSlideProperties
(unhide kept slides) -> stale banners -> deleteObject (everything else, templates
included) -> updateSlidesPosition (one move per slide, in plan order) ->
replaceAllText (generated-slide tokens scoped to their page, then client tokens).
writeControl.requiredRevisionId comes from the fresh read.

Exit codes: 0 ok, 2 bad input, 3 guard refused.
"""

import argparse
import os
import sys

from ftb_common import (EXIT_BAD_INPUT, EXIT_GUARD, assert_not_master, fail, load_json_loose, load_valid_index,
                        now_iso, slides_by_id, write_json)
from plan_check import plan_hash
from slides_json import content_hash, load_presentations

GENERATED_BLOCKS = ("theory", "hands-on", "recap", "appendix")


def guard(message):
    print(f"GUARD: {message}", file=sys.stderr)
    sys.exit(EXIT_GUARD)


def check_approved(plan):
    if not plan.get("approved"):
        guard("plan is not approved: run plan_check.py approve after the trainer says yes")
    if plan.get("plan_hash") != plan_hash(plan):
        guard("plan changed after approval: re-check and re-approve it")


def planned_fingerprints(plan, day_number=None):
    """master_object_id -> (slide_id, content_hash) for every slide and template the plan (or one day) uses."""
    found = {}
    for day in plan["days"]:
        if day_number is not None and day["day"] != day_number:
            continue
        for item in day["items"]:
            for ref in item["slides"]:
                found[ref["master_object_id"]] = (ref["slide_id"], ref.get("content_hash", ""))
    for template in plan.get("templates", {}).values():
        found[template["master_object_id"]] = (template["slide_id"], template.get("content_hash", ""))
    return found


def check_drift(plan, snap):
    """The index given is the very version the plan was made from."""
    pinned = plan["index"]
    if snap["version"] != pinned["version"] or snap["hash"] != pinned["hash"]:
        guard(f"the plan was made from index v{pinned['version']:03d} ({pinned['hash']}), this is "
              f"v{snap['version']:03d} ({snap['hash']}): load the plan's version, or re-run /plan on the new one")
    if (snap.get("release") or {}).get("deck_id") != pinned["release_deck_id"]:
        guard("the plan and its index name different release decks")
    index = slides_by_id(snap)
    changed = [sid for sid, fingerprint in planned_fingerprints(plan).values()
               if index.get(sid, {}).get("content_hash") != fingerprint]
    if changed:
        guard(f"the index differs from the plan for: {', '.join(sorted(set(changed)))}. Re-run /plan")


def check_fingerprints(plan, day_number, slides):
    """Every planned slide in the fresh copy still has the fingerprint it was indexed with."""
    by_object = {s["objectId"]: s for s in slides}
    changed = [sid for oid, (sid, fingerprint) in planned_fingerprints(plan, day_number).items()
               if oid in by_object and content_hash(by_object[oid]) != fingerprint]
    if changed:
        guard(f"slides in the copy differ from index v{plan['index']['version']:03d}: {', '.join(sorted(changed))}. "
              "The copy was not made from the plan's release deck, or the release deck was edited after "
              "publishing; a maintainer locks it and runs /reindex, then re-plan")


def schedule_lines(day):
    lines = []
    for entry in day["schedule"]:
        label = entry["title"] if entry["kind"] == "item" else entry["label"]
        lines.append(f"{entry['start']}–{entry['end']}  {label}")
    return "\n".join(lines)


def week_lines(plan):
    lines = []
    for day in plan["days"]:
        titles = ", ".join(i["title"] for i in day["items"] if i["block"] != "appendix")
        when = f" · {day['date']}" if day.get("date") else ""
        lines.append(f"Day {day['day']}{when} · {day['title']}: {titles}")
    return "\n".join(lines)


def deck_order(plan, day_number):
    """The day deck, slide by slide: generated slides (from templates) and kept master slides."""
    day = next((d for d in plan["days"] if d["day"] == day_number), None)
    if day is None:
        fail(EXIT_BAD_INPUT, f"day {day_number} not in plan")
    templates = plan.get("templates", {})
    common = {"{{client}}": plan["client"], "{{day.number}}": str(day["day"]), "{{day.title}}": day["title"],
              "{{day.date}}": day.get("date", "")}
    order = []

    def generated(kind, new_id, tokens):
        if kind in templates:
            order.append({"kind": "generated", "template": kind, "object_id": new_id,
                          "source_object_id": templates[kind]["master_object_id"], "tokens": {**common, **tokens}})

    if day_number == plan["days"][0]["day"] and len(plan["days"]) > 1:
        generated("weekly_agenda", f"ftb_d{day_number}_week", {"{{week}}": week_lines(plan)})
    generated("daily_agenda", f"ftb_d{day_number}_agenda", {"{{agenda}}": schedule_lines(day)})
    for item in day["items"]:
        if item["block"] in GENERATED_BLOCKS and item.get("divider", True) and (item["slides"] or
                                                                                item["block"] == "hands-on"):
            generated("divider", f"ftb_d{day_number}_{item['item_id']}_div",
                      {"{{session.title}}": item["title"], "{{session.time}}": f"{item['start']}–{item['end']}",
                       "{{session.trainer}}": item.get("trainer", ""), "{{session.block}}": item["block"]})
        for ref in item["slides"]:
            order.append({"kind": "slide", "object_id": ref["master_object_id"], "slide_id": ref["slide_id"],
                          "banner": ref.get("banner", False), "status": ref.get("status", "")})
    return order


def build_requests(plan, day_number, copy_header):
    order = deck_order(plan, day_number)
    copy_slides = copy_header.get("slides", [])
    present = {s["objectId"] for s in copy_slides}
    missing = [e["object_id"] for e in order if e["kind"] == "slide" and e["object_id"] not in present]
    missing += [e["source_object_id"] for e in order if e["kind"] == "generated" and e["source_object_id"] not in present]
    if missing:
        guard(f"{len(missing)} planned slides are not in the copy: {', '.join(sorted(set(missing)))}")

    requests = []
    for entry in order:
        if entry["kind"] == "generated":
            requests.append({"duplicateObject": {"objectId": entry["source_object_id"],
                                                 "objectIds": {entry["source_object_id"]: entry["object_id"]}}})
    skipped = {s["objectId"] for s in copy_slides if (s.get("slideProperties") or {}).get("isSkipped")}
    for entry in order:
        if entry["kind"] == "generated" or entry["object_id"] in skipped:
            requests.append({"updateSlideProperties": {"objectId": entry["object_id"],
                                                       "slideProperties": {"isSkipped": False},
                                                       "fields": "isSkipped"}})
    for n, entry in enumerate(e for e in order if e.get("banner")):
        box = f"ftb_banner_{n:03d}"
        requests += [
            {"createShape": {"objectId": box, "shapeType": "TEXT_BOX", "elementProperties": {
                "pageObjectId": entry["object_id"],
                "size": {"width": {"magnitude": 4200000, "unit": "EMU"}, "height": {"magnitude": 320000, "unit": "EMU"}},
                "transform": {"scaleX": 1, "scaleY": 1, "translateX": 150000, "translateY": 80000, "unit": "EMU"}}}},
            {"insertText": {"objectId": box, "text": f"REVIEW BEFORE DELIVERY: content {entry['status']}"}},
            {"updateTextStyle": {"objectId": box, "fields": "bold,foregroundColor", "style": {
                "bold": True, "foregroundColor": {"opaqueColor": {"rgbColor": {"red": 0.8, "green": 0.1, "blue": 0.1}}}}}},
        ]
    keep = {e["object_id"] for e in order}
    for slide in copy_slides:
        if slide["objectId"] not in keep:
            requests.append({"deleteObject": {"objectId": slide["objectId"]}})
    for index, entry in enumerate(order):
        requests.append({"updateSlidesPosition": {"slideObjectIds": [entry["object_id"]], "insertionIndex": index}})
    for entry in order:
        for token, value in entry.get("tokens", {}).items():
            requests.append({"replaceAllText": {"containsText": {"text": token, "matchCase": True},
                                                "replaceText": value, "pageObjectIds": [entry["object_id"]]}})
    for token, value in plan.get("client_tokens", {}).items():
        requests.append({"replaceAllText": {"containsText": {"text": token, "matchCase": True}, "replaceText": value}})
    return order, requests


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("precheck")
    p.add_argument("--plan", required=True)
    p.add_argument("--index", required=True, help="the index version file the plan was made from")
    r = sub.add_parser("record-copy")
    r.add_argument("--plan", required=True)
    r.add_argument("--state", required=True)
    r.add_argument("--day", type=int, required=True)
    r.add_argument("--copy-result", required=True, help="saved copy_file result")
    r.add_argument("--folder-id", help="the 01_Builds/vN folder the copy went into")
    r.add_argument("--index", required=True)
    q = sub.add_parser("requests")
    q.add_argument("--plan", required=True)
    q.add_argument("--state", required=True)
    q.add_argument("--day", type=int, required=True)
    q.add_argument("--copy-read", nargs="+", required=True,
                   help="fresh read_presentation of the copy with the text mask (chunks in deck order)")
    q.add_argument("--index", required=True)
    q.add_argument("--out", required=True)
    args = parser.parse_args()

    plan = load_json_loose(args.plan)
    check_approved(plan)

    if args.cmd == "precheck":
        check_drift(plan, load_valid_index(args.index))
        for day in plan["days"]:
            order = deck_order(plan, day["day"])
            generated = sum(1 for e in order if e["kind"] == "generated")
            print(f"day {day['day']}: {len(order)} slides ({generated} generated)")
        print(f"precheck: OK, plan approved; copy the release deck {plan['index']['release_deck_id']} "
              f"(index v{plan['index']['version']:03d}) once per day")
        return

    if args.cmd == "record-copy":
        copy = load_json_loose(args.copy_result)
        copy_id = copy.get("id") or copy.get("fileId")
        if not copy_id:
            fail(EXIT_BAD_INPUT, f"{args.copy_result} has no file id: save the raw copy_file result")
        assert_not_master(copy_id, load_valid_index(args.index))
        if copy.get("mimeType") not in (None, "application/vnd.google-apps.presentation"):
            fail(EXIT_BAD_INPUT, f"copy is {copy.get('mimeType')}, not Google Slides")
        fresh = {"training_id": plan["training_id"], "build_version": plan["build_version"],
                 "plan_hash": plan["plan_hash"], "days": {}}
        state = load_json_loose(args.state) if os.path.exists(args.state) else fresh
        if state["plan_hash"] != plan["plan_hash"]:
            guard("build_state.json belongs to another plan: start a new build version")
        state["days"][str(args.day)] = {"presentation_id": copy_id, "title": copy.get("title", ""),
                                        "url": copy.get("viewUrl", ""), "folder_id": args.folder_id or
                                        copy.get("parentId", ""), "copied_at": now_iso()}
        write_json(args.state, state)
        print(f"recorded day {args.day} copy {copy_id}")
        return

    snap = load_valid_index(args.index)
    check_drift(plan, snap)
    state = load_json_loose(args.state)
    if state.get("plan_hash") != plan["plan_hash"]:
        guard("build_state.json belongs to another plan")
    recorded = (state.get("days") or {}).get(str(args.day), {}).get("presentation_id")
    meta, slides = load_presentations(args.copy_read)
    header = {"presentationId": meta.get("presentationId", ""), "revisionId": meta.get("revisionId"),
              "slides": slides}
    target = header["presentationId"]
    assert_not_master(target, snap)
    if not recorded or target != recorded:
        guard(f"presentation {target} is not the copy recorded for day {args.day} ({recorded}); "
              "builds only write to IDs returned by copy_file")
    if not header.get("revisionId"):
        fail(EXIT_BAD_INPUT, "copy read has no revisionId: include presentationId,revisionId in the field mask")
    check_fingerprints(plan, args.day, slides)

    order, requests = build_requests(plan, args.day, header)
    batch = {"presentationId": target, "requests": requests,
             "writeControl": {"requiredRevisionId": header["revisionId"]}}
    write_json(args.out, batch)
    kinds = {}
    for request in requests:
        kind = next(iter(request))
        kinds[kind] = kinds.get(kind, 0) + 1
    print(f"day {args.day}: {len(order)} slides in the deck; " + ", ".join(f"{k} {v}" for k, v in kinds.items()))
    print(f"batch: {args.out} (requiredRevisionId {header['revisionId'][:12]}…)")


if __name__ == "__main__":
    main()
