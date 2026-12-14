#!/usr/bin/env python3
"""Complete a draft plan and run every plan-time check; approve a checked plan.

    python3 scripts/plan_check.py check --draft .ftb/<t>/plan_draft.json --spec .ftb/<t>/spec.json \
        --verify .ftb/verify.json --out .ftb/<t>/plan.json
    python3 scripts/plan_check.py approve --plan .ftb/<t>/plan.json --by "Trainer Name"

The draft is what Claude wrote: per day, per item_id, the ordered slide_ids, a
rating (covered/partial/missing), near_misses, a rationale, and optional
adaptation proposals for slides whose example does not fit the client:
  "adaptations": [{"slide_id": "ONT-004", "proposal": "use a claims-triage example
                   instead of the manufacturing shift story", "alternative_slide_id": "ONT-009"}]
Nothing is rewritten: proposals go to the trainer's adaptation list and the manifest.
Slides still carrying another client's terms (client_refs) block the plan (I-7). `check` merges in
the spec (titles, times, minutes), the index facts per slide including its content_hash
(/build refuses a slide whose fingerprint differs), the index version it was made from (/build copies
that version's release deck), and the flags. `approve` refuses a plan with
blocking flags and stamps approved_by/at and plan_hash; /build executes only that.

Exit codes: 0 ok, 1 blocking flags (plan still written so the report can be read),
2 bad input.
"""

import argparse
import sys

from ftb_common import (EXIT_BAD_INPUT, EXIT_CHECK_FAILED, canonical_hash, domain_match, effective_status, fail,
                        foreign_terms, is_yes, level_rank, load_json_loose, load_valid_index, now_iso,
                        registry_clients, slides_by_id, thresholds, write_json)

CONTENT_TYPES_EXCLUDED = {"divider", "agenda", "title", "team"}


class Flags:
    def __init__(self):
        self.items = []

    def add(self, severity, check, message, day=None, item_id=None, slide_id=None):
        self.items.append({"severity": severity, "check": check, "day": day, "item_id": item_id,
                           "slide_id": slide_id, "message": message})

    def count(self, severity):
        return sum(1 for f in self.items if f["severity"] == severity)


def minutes(row, limits):
    value = row.get("est_minutes")
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(limits.get(f"minutes_{row.get('slide_type') or 'concept'}", 3))


def templates_in(snap):
    found = {}
    for row in snap["slides"]:
        kind = row.get("template_kind")
        if kind and is_yes(row.get("generated")) and str(row.get("status")).lower() != "retired":
            found.setdefault(kind, {"slide_id": row["slide_id"], "master_object_id": row["master_object_id"],
                                    "content_hash": row.get("content_hash", ""),
                                    "placeholders": row.get("placeholders", [])})
    return found


def alternatives(row, snap, training, clients, exclude, limit=5):
    """Slides on the same topics that are domain-neutral or in the client's domain and carry no other
    client's terms. Listed (not ranked beyond index order) so the trainer can swap the example."""
    topics = set(row.get("topics", []))
    found = []
    for other in snap["slides"]:
        if other["slide_id"] in exclude or not topics & set(other.get("topics", [])):
            continue
        if is_yes(other.get("generated")) or str(other.get("status")).lower() == "retired":
            continue
        if domain_match(other, training["domain"]) == "no" or foreign_terms(other, training["client"], clients):
            continue
        found.append(other["slide_id"])
    return found[:limit] + ([f"+{len(found) - limit} more"] if len(found) > limit else [])


def check(draft, spec, snap, verify):
    flags = Flags()
    limits = thresholds(snap)
    index = slides_by_id(snap)
    training = spec["training"]
    spec_rank = level_rank(training["level"])
    tokens = training["client_tokens"]
    draft_days = {int(d["day"]): d for d in draft.get("days", [])}
    templates = templates_in(snap)
    clients = registry_clients(snap)
    proposals = {}  # (day, slide_id) -> proposal from the draft
    deck_order = []  # (day, slide_id) across the whole training, for prerequisites

    for warning in spec.get("warnings", []):
        if "past its end" in warning:
            flags.add("warning", "time_overrun", warning)

    days = []
    for spec_day in spec["days"]:
        number = spec_day["day"]
        draft_items = {i["item_id"]: i for i in draft_days.get(number, {}).get("items", [])}
        unknown_items = set(draft_items) - {i["item_id"] for i in spec_day["items"]}
        for item_id in sorted(unknown_items):
            flags.add("blocking", "plan_shape", f"item {item_id} is not in the spec", day=number, item_id=item_id)
        seen, items = set(), []
        for spec_item in spec_day["items"]:
            picked = draft_items.get(spec_item["item_id"], {})
            refs = []
            for slide_id in picked.get("slides", []):
                row = index.get(slide_id)
                if not row:
                    flags.add("blocking", "plan_shape", f"unknown slide_id {slide_id}", number,
                              spec_item["item_id"], slide_id)
                    continue
                if slide_id in seen:
                    flags.add("blocking", "plan_shape", f"{slide_id} appears twice in day {number}", number,
                              spec_item["item_id"], slide_id)
                    continue
                if is_yes(row.get("generated")):
                    flags.add("blocking", "plan_shape", f"{slide_id} is a generated template; the build makes "
                              "agendas and dividers itself", number, spec_item["item_id"], slide_id)
                    continue
                seen.add(slide_id)
                status = effective_status(row, limits)
                refs.append({"slide_id": slide_id, "master_object_id": row["master_object_id"],
                             "content_hash": row.get("content_hash", ""),
                             "title": row.get("title", ""), "est_minutes": minutes(row, limits),
                             "status": status, "banner": status in ("review due", "outdated")})
                deck_order.append((number, slide_id))
            picked_ids = {ref["slide_id"] for ref in refs}
            for proposal in picked.get("adaptations", []):
                sid, alt = proposal.get("slide_id"), proposal.get("alternative_slide_id")
                if sid not in picked_ids:
                    flags.add("blocking", "plan_shape", f"adaptation for {sid}, which is not in this item", number,
                              spec_item["item_id"], sid)
                elif alt and alt not in index:
                    flags.add("blocking", "plan_shape", f"alternative {alt} for {sid} is not in the index", number,
                              spec_item["item_id"], sid)
                else:
                    proposals[(number, sid)] = proposal
            rating = picked.get("rating") or ("covered" if refs else "missing")
            if spec_item["block"] in ("theory", "recap") and not refs:
                rating = "missing"
            items.append(dict(spec_item, slides=refs, rating=rating,
                              near_misses=picked.get("near_misses", []), rationale=picked.get("rationale", ""),
                              divider=picked.get("divider", True)))
        days.append({"day": number, "date": spec_day["date"], "title": spec_day["title"],
                     "start": spec_day["start"], "end": spec_day["end"], "schedule": spec_day["schedule"],
                     "items": items})

    position = {key: i for i, key in enumerate(deck_order)}
    seen_all = {slide_id for _, slide_id in deck_order}
    first_seen = {}
    for i, (_, slide_id) in enumerate(deck_order):
        first_seen.setdefault(slide_id, i)

    adaptations = []
    for day in days:
        number = day["day"]
        content, above = 0, 0
        unreviewed, unchecked_pics, variants = [], [], {}
        for item in day["items"]:
            item_id = item["item_id"]
            if item["rating"] == "missing" and item["block"] in ("theory", "recap"):
                flags.add("warning", "topic_missing", f"'{item['title']}' has no matching slides"
                          + ("" if item["near_misses"] else "; widen before rating missing and list near-misses"),
                          number, item_id)
            elif item["rating"] == "partial":
                flags.add("warning", "topic_partial", f"'{item['title']}' only partly covered", number, item_id)
            est = sum(ref["est_minutes"] for ref in item["slides"])
            tolerance = 1 + float(limits["time_overrun_tolerance_pct"]) / 100
            if item["block"] != "hands-on" and est > item["planned_minutes"] * tolerance:
                flags.add("warning", "time_overrun", f"'{item['title']}': {est:g} est. min for "
                          f"{item['planned_minutes']} planned (D-4)", number, item_id)
            off_persona = 0
            for ref in item["slides"]:
                row, slide_id = index[ref["slide_id"]], ref["slide_id"]
                rank = level_rank(row.get("level"))
                if str(row.get("slide_type")) not in CONTENT_TYPES_EXCLUDED:
                    content += 1
                    if rank is not None and spec_rank is not None and rank > spec_rank:
                        above += 1
                        if not item["include_above_level"]:
                            flags.add("warning", "level_mismatch", f"{slide_id} is {row.get('level')} in a "
                                      f"{training['level']} track (D-2)",
                                      number, item_id, slide_id)
                for prereq in row.get("prerequisites", []):
                    if prereq not in first_seen:
                        flags.add("warning", "missing_prerequisite", f"{slide_id} needs {prereq}, not in the "
                                  "plan (D-3)", number, item_id, slide_id)
                    elif first_seen[prereq] > position[(number, slide_id)]:
                        flags.add("warning", "missing_prerequisite", f"{slide_id} comes before its "
                                  f"prerequisite {prereq} (D-3)", number, item_id, slide_id)
                if ref["banner"]:
                    flags.add("warning", "stale_content", f"{slide_id} is {ref['status']}; it goes in with a "
                              "visible banner (D-5)", number, item_id, slide_id)
                    adaptations.append({"slide_id": slide_id, "day": number, "kind": "stale",
                                        "what": f"status {ref['status']}: review before delivery"})
                if str(row.get("status")).lower() == "draft":
                    unreviewed.append(slide_id)
                if is_yes(row.get("contains_screenshots")) and not str(row.get("screenshots_checked") or "").strip():
                    unchecked_pics.append(slide_id)
                foreign = foreign_terms(row, training["client"], clients)
                if foreign:
                    flags.add("blocking", "client_reference", f"{slide_id} still carries another client's terms "
                              f"({', '.join(foreign)}): sanitise it in the master (I-7) or pick an alternative: "
                              + (", ".join(alternatives(row, snap, training, clients, seen_all)) or "none found"),
                              number, item_id, slide_id)
                proposal = proposals.get((number, slide_id))
                if domain_match(row, training["domain"]) == "no":
                    domain = str(row.get("domain") or "").lower() or "another domain"
                    alts = alternatives(row, snap, training, clients, seen_all)
                    fill = [p for p in row.get("placeholders", []) if p in tokens]
                    if not proposal and not fill:
                        flags.add("warning", "wrong_domain", f"{slide_id} uses a {domain} example, the client is "
                                  f"{training['domain'] or 'unspecified'}; propose an adaptation or swap for: "
                                  + (", ".join(alts) or "no neutral alternative"), number, item_id, slide_id)
                    adaptations.append({"slide_id": slide_id, "day": number, "kind": "domain",
                                        "what": row.get("domain_replace") or f"{domain} example",
                                        "proposal": (proposal or {}).get("proposal", ""),
                                        "alternative_slide_id": (proposal or {}).get("alternative_slide_id", ""),
                                        "alternatives": alts})
                elif proposal:
                    adaptations.append({"slide_id": slide_id, "day": number, "kind": "proposal",
                                        "what": row.get("domain_replace") or "trainer adaptation",
                                        "proposal": proposal.get("proposal", ""),
                                        "alternative_slide_id": proposal.get("alternative_slide_id", ""),
                                        "alternatives": []})
                for token in row.get("placeholders", []):
                    if token not in tokens:
                        flags.add("blocking", "leftover_placeholder", f"{slide_id} carries {token} and the spec "
                                  "gives no value for it (training.client_tokens)", number, item_id, slide_id)
                if row.get("variant_group"):
                    variants.setdefault(row["variant_group"], []).append(slide_id)
                if str(row.get("depth")).lower() == "backup" and item["block"] != "appendix" \
                        and not item["include_backup"]:
                    flags.add("info", "backup_in_main_flow", f"{slide_id} is a backup slide outside the appendix",
                              number, item_id, slide_id)
                personas = {p.lower() for p in row.get("personas", [])}
                if training["personas"] and personas and not personas & set(training["personas"]):
                    off_persona += 1
            if item["slides"] and off_persona * 100 / len(item["slides"]) > float(limits["persona_mismatch_pct"]):
                flags.add("info", "persona_mismatch", f"{off_persona}/{len(item['slides'])} slides in "
                          f"'{item['title']}' target other personas", number, item_id)
        if content and above * 100 / content > float(limits["level_above_max_pct"]):
            flags.add("warning", "level_mismatch", f"day {number}: {above}/{content} content slides above "
                      f"level (max {limits['level_above_max_pct']}%)", number)
        if unreviewed:
            flags.add("warning", "unreviewed_entry", f"day {number}: {len(unreviewed)} slides are still draft: "
                      f"{', '.join(unreviewed)}", number)
        if unchecked_pics:
            flags.add("warning", "unchecked_screenshot", f"day {number}: {len(unchecked_pics)} slides with "
                      f"pictures have no visual check: {', '.join(unchecked_pics)}", number)
        for group, members in variants.items():
            if len(members) > 1:
                flags.add("warning", "duplicate_variant", f"variant group {group} appears {len(members)} times: "
                          + ", ".join(members), number)

    needed = {"daily_agenda"} | ({"weekly_agenda"} if len(days) > 1 else set()) | {"divider"}
    for kind in sorted(needed - set(templates)):
        flags.add("warning", "missing_template", f"no {kind} template slide in the index; the build skips it")

    verified = (verify or {}).get("index") or {}
    plan = {
        "plan_version": 1,
        "training_id": draft.get("training_id") or training.get("id") or "",
        "build_version": draft.get("build_version", "v1"),
        "client": training["client"],
        "level": training["level"],
        "domain": training["domain"],
        "personas": training["personas"],
        "client_tokens": tokens,
        "team": training["team"],
        "spec_hash": spec["spec_hash"],
        "index": {"version": snap["version"], "hash": snap["hash"], "created_at": snap["created_at"],
                  "release_deck_id": (snap.get("release") or {}).get("deck_id", ""),
                  "master_deck_id": snap["master_deck_id"]},
        "templates": templates,
        "checked_at": now_iso(),
        "days": days,
        "adaptations": adaptations,
        "flags": flags.items,
        "summary": {s: flags.count(s) for s in ("blocking", "warning", "info")},
        "approved": None,
    }
    if verified.get("hash") != snap["hash"]:
        flags.add("blocking", "plan_drift", f"/verify checked index v{verified.get('version', '?')}, this is "
                  f"v{snap['version']:03d}: run /verify, then plan again")
    if not (snap.get("release") or {}).get("deck_id"):
        flags.add("blocking", "plan_drift", "the index has no release deck: a maintainer runs /reindex")
    plan["summary"]["blocking"] = flags.count("blocking")
    return plan


def plan_hash(plan):
    return canonical_hash({k: v for k, v in plan.items() if k not in ("approved", "plan_hash")})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--draft", required=True)
    c.add_argument("--spec", required=True)
    c.add_argument("--verify", required=True, help=".ftb/verify.json from verify_env.py")
    c.add_argument("--index", help="index version file (default .ftb/index/current.json)")
    c.add_argument("--out", required=True)
    a = sub.add_parser("approve")
    a.add_argument("--plan", required=True)
    a.add_argument("--by", required=True, help="name of the approving trainer")
    args = parser.parse_args()

    if args.cmd == "check":
        plan = check(load_json_loose(args.draft), load_json_loose(args.spec), load_valid_index(args.index),
                     load_json_loose(args.verify))
        write_json(args.out, plan)
        for flag in plan["flags"]:
            where = " ".join(str(x) for x in (f"day {flag['day']}" if flag["day"] else "", flag["item_id"] or "")
                             if x)
            print(f"{flag['severity'].upper():8} {flag['check']:22} {where:12} {flag['message']}")
        slides = sum(len(i["slides"]) for d in plan["days"] for i in d["items"])
        print(f"plan: {len(plan['days'])} days, {slides} slides; blocking {plan['summary']['blocking']}, "
              f"warning {plan['summary']['warning']}, info {plan['summary']['info']} -> {args.out}")
        if plan["summary"]["blocking"]:
            sys.exit(EXIT_CHECK_FAILED)
    else:
        plan = load_json_loose(args.plan)
        if "summary" not in plan:
            fail(EXIT_BAD_INPUT, f"{args.plan} is not a checked plan; run plan_check.py check first")
        if plan["summary"]["blocking"]:
            print(f"refusing: {plan['summary']['blocking']} blocking flags. Fix the spec or plan and re-check.")
            sys.exit(EXIT_CHECK_FAILED)
        plan["plan_hash"] = plan_hash(plan)
        plan["approved"] = {"by": args.by, "at": now_iso()}
        write_json(args.plan, plan)
        print(f"approved by {args.by}, plan_hash {plan['plan_hash']}")


if __name__ == "__main__":
    main()
