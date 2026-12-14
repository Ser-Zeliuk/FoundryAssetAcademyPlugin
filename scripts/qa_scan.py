#!/usr/bin/env python3
"""QA a built day deck: the safety net after copy-and-prune.

    # tool call first: a full read_presentation of the built copy (text, notes, alt text, links),
    # in chunks if large, saved in deck order
    python3 scripts/qa_scan.py --plan plan.json --state build_state.json --day 1 \
        --deck .ftb/<t>/built_day1_*.json --out .ftb/<t>/qa_day1.json

Blocking: a client-registry term (any client but this one) in slide text, tables,
notes, alt text or links (X1 surfaces), or on a layout or master; a leftover placeholder ([Client, [Project,
<client, {{); slide count or order different from the plan.
Warning: pictures on slides without a visual check date (text scans cannot see
names in screenshots); a stale slide without its banner.

Exit codes: 0 deliverable, 1 blocking findings (report still written), 2 bad input.
"""

import argparse
import re
import sys

from ftb_common import (EXIT_BAD_INPUT, EXIT_CHECK_FAILED, LEFTOVER_RE, SEED_REGISTRY, fail, load_json_loose,
                        load_valid_index, now_iso, slides_by_id, write_json)
from build_requests import deck_order
from slides_json import image_count, iter_elements, load_presentations, slide_surfaces


def registry(snap, client):
    terms = {t: c for t, _, c in SEED_REGISTRY}
    terms.update({str(r["term"]): str(r.get("client", "")) for r in snap.get("client_registry", [])})
    own = client.strip().lower()
    return {t: c for t, c in terms.items() if c.strip().lower() != own and t.strip().lower() != own}


def scan(plan, day, slides, snap, other_pages=()):
    findings = []

    def add(severity, check, message, position=None, object_id=None):
        findings.append({"severity": severity, "check": check, "position": position, "object_id": object_id,
                         "message": message})

    expected = [e["object_id"] for e in deck_order(plan, day)]
    actual = [s["objectId"] for s in slides]
    if actual != expected:
        missing = [o for o in expected if o not in actual]
        extra = [o for o in actual if o not in expected]
        add("blocking", "plan_mismatch", f"deck has {len(actual)} slides, plan {len(expected)}; "
            f"missing {missing or 'none'}, extra {extra or 'none'}"
            + ("" if missing or extra else "; same slides, different order"))

    terms = registry(snap, plan["client"])
    patterns = [(t, re.compile(r"(?<!\w)" + re.escape(t) + r"(?!\w)", re.IGNORECASE)) for t in terms]
    index = slides_by_id(snap)
    by_object = {r["master_object_id"]: r for r in index.values()}
    banner_slides = {e["object_id"] for e in deck_order(plan, day) if e.get("banner")}
    unchecked = []
    for position, slide in enumerate(slides, 1):
        oid = slide["objectId"]
        for surface, element_id, text in slide_surfaces(slide):
            for term, pattern in patterns:
                if pattern.search(text):
                    add("blocking", "client_term", f"'{term}' ({terms[term]}) in {surface}"
                        + (f" element {element_id}" if element_id else ""), position, oid)
            for match in LEFTOVER_RE.finditer(text):
                snippet = text[match.start():match.start() + 30].split("\n")[0]
                add("blocking", "leftover_placeholder", f"'{snippet}' in {surface}", position, oid)
        row = by_object.get(oid)
        if image_count(slide) and not (row and str(row.get("screenshots_checked") or "").strip()):
            unchecked.append(position)
        if oid in banner_slides:
            has_banner = any(str(el.get("objectId", "")).startswith("ftb_banner_")
                             for el in iter_elements(slide.get("pageElements")))
            if not has_banner:
                add("warning", "stale_without_banner", "stale slide has no review banner", position, oid)
    for kind, page in other_pages:  # layouts and masters reach every slide that uses them
        for surface, element_id, text in slide_surfaces(page):
            for term, pattern in patterns:
                if pattern.search(text):
                    add("blocking", "client_term", f"'{term}' ({terms[term]}) on {kind} {page['objectId']} "
                        f"({surface})", None, page["objectId"])
    if unchecked:
        add("warning", "unchecked_screenshot", f"{len(unchecked)} slides with pictures lack a visual check "
            f"(positions {', '.join(map(str, unchecked))}): look at them before delivery")
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--day", type=int, required=True)
    parser.add_argument("--deck", nargs="+", required=True, help="read_presentation result(s) of the built copy")
    parser.add_argument("--index", help="index version file (default .ftb/index/current.json)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    plan = load_json_loose(args.plan)
    state = load_json_loose(args.state)
    recorded = (state.get("days") or {}).get(str(args.day), {}).get("presentation_id")
    meta, slides = load_presentations(args.deck)
    if meta.get("presentationId") and meta["presentationId"] != recorded:
        fail(EXIT_BAD_INPUT, f"deck {meta['presentationId']} is not the day {args.day} copy {recorded}")
    findings = scan(plan, args.day, slides, load_valid_index(args.index), meta.get("other_pages", []))
    blocking = sum(1 for f in findings if f["severity"] == "blocking")
    write_json(args.out, {"day": args.day, "presentation_id": recorded, "scanned_at": now_iso(),
                          "slides": len(slides), "deliverable": blocking == 0, "findings": findings})
    for f in findings:
        where = f"slide {f['position']}" if f["position"] else ""
        print(f"{f['severity'].upper():8} {f['check']:22} {where:10} {f['message']}")
    print(f"day {args.day}: {len(slides)} slides scanned, {blocking} blocking, "
          f"{len(findings) - blocking} other -> {args.out}")
    if blocking:
        print("NOT DELIVERABLE until the blocking findings are fixed")
        sys.exit(EXIT_CHECK_FAILED)


if __name__ == "__main__":
    main()
