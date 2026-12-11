#!/usr/bin/env python3
"""Turn an approved plan into one guarded Slides batchUpdate per day deck.

    # before any copy exists:
    python3 scripts/build_requests.py precheck --plan plan.json --verify .ftb/verify.json
    # after each copy_file call (save its result):
    python3 scripts/build_requests.py record-copy --plan plan.json --state build_state.json \
        --day 1 --copy-result .ftb/<t>/copy_day1.json [--folder-id <01_Builds/vN id>]
    # after a fresh masked read of that copy (presentationId,revisionId,slides(objectId,slideProperties(isSkipped))):
    python3 scripts/build_requests.py requests --plan plan.json --state build_state.json --day 1 \
        --copy-header .ftb/<t>/copy_day1_header.json --verify .ftb/verify.json --out .ftb/<t>/batch_day1.json

Guards (exit 3, nothing written): the master's ID (D-1); a presentation ID that
copy_file did not return in this build; an unapproved or edited-after-approval
plan; drift (the master was modified, or the index snapshot content changed,
since the plan was checked); planned slides missing from the copy.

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

from ftb_common import (EXIT_BAD_INPUT, EXIT_GUARD, assert_not_master, fail, load_json_loose, load_snapshot,
                        master_id, now_iso, snapshot_hash, write_json)
from plan_check import plan_hash

GENERATED_BLOCKS = ("theory", "hands-on", "recap", "appendix")


def guard(message):
    print(f"GUARD: {message}", file=sys.stderr)
    sys.exit(EXIT_GUARD)


def check_approved(plan):
    if not plan.get("approved"):
        guard("plan is not approved: run plan_check.py approve after the trainer says yes")
    if plan.get("plan_hash") != plan_hash(plan):
        guard("plan changed after approval: re-check and re-approve it")


def check_drift(plan, verify, snap):
    master = (verify or {}).get("master") or {}
    if master.get("id") != master_id():
        guard("verify.json is not for the configured master: run /verify")
    if master.get("modifiedTime") != plan["master"].get("modifiedTime"):
        guard(f"plan drift: master modified {master.get('modifiedTime')}, plan was made against "
              f"{plan['master'].get('modifiedTime')}. Re-run /plan")
    if snapshot_hash(snap) != plan.get("snapshot_hash"):
        guard("plan drift: the index snapshot content changed since the plan was checked. Re-run /plan")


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
    p.add_argument("--verify", required=True)
    p.add_argument("--snapshot")
    r = sub.add_parser("record-copy")
    r.add_argument("--plan", required=True)
    r.add_argument("--state", required=True)
    r.add_argument("--day", type=int, required=True)
    r.add_argument("--copy-result", required=True, help="saved copy_file result")
    r.add_argument("--folder-id", help="the 01_Builds/vN folder the copy went into")
    q = sub.add_parser("requests")
    q.add_argument("--plan", required=True)
    q.add_argument("--state", required=True)
    q.add_argument("--day", type=int, required=True)
    q.add_argument("--copy-header", required=True, help="fresh read_presentation of the copy")
    q.add_argument("--verify", required=True)
    q.add_argument("--snapshot")
    q.add_argument("--out", required=True)
    args = parser.parse_args()

    plan = load_json_loose(args.plan)
    check_approved(plan)

    if args.cmd == "precheck":
        check_drift(plan, load_json_loose(args.verify), load_snapshot(args.snapshot))
        for day in plan["days"]:
            order = deck_order(plan, day["day"])
            generated = sum(1 for e in order if e["kind"] == "generated")
            print(f"day {day['day']}: {len(order)} slides ({generated} generated)")
        print("precheck: OK, plan approved and no drift")
        return

    if args.cmd == "record-copy":
        copy = load_json_loose(args.copy_result)
        copy_id = copy.get("id") or copy.get("fileId")
        if not copy_id:
            fail(EXIT_BAD_INPUT, f"{args.copy_result} has no file id: save the raw copy_file result")
        assert_not_master(copy_id)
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

    check_drift(plan, load_json_loose(args.verify), load_snapshot(args.snapshot))
    state = load_json_loose(args.state)
    if state.get("plan_hash") != plan["plan_hash"]:
        guard("build_state.json belongs to another plan")
    recorded = (state.get("days") or {}).get(str(args.day), {}).get("presentation_id")
    header = load_json_loose(args.copy_header)
    target = header.get("presentationId", "")
    assert_not_master(target)
    if not recorded or target != recorded:
        guard(f"presentation {target} is not the copy recorded for day {args.day} ({recorded}); "
              "builds only write to IDs returned by copy_file")
    if not header.get("revisionId"):
        fail(EXIT_BAD_INPUT, "copy header has no revisionId: read it with fields presentationId,revisionId,slides")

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
