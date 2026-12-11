#!/usr/bin/env python3
"""Write the build manifest (xlsx, uploaded as a Sheet) and the build report (markdown).

    python3 scripts/manifest.py --plan plan.json --state build_state.json \
        --qa .ftb/<t>/qa_day*.json --by "Name" --out-dir .ftb/<t>/

The manifest points at index entries; it never copies the index. Columns: day,
position, slide_id, master_object_id, deck_object_id, title, summary, keywords
(topics), source, status, adaptation needed, minutes. The report follows the
slide-changer review-log layout: status counts, mapping, replacements, pictures,
open items. It also prints the Build log row for the index Sheet.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import os

from ftb_common import (PLUGIN_ROOT, atomic_write, domain_match, load_json_loose, load_snapshot, now_iso,
                        slides_by_id)
from build_requests import deck_order
from xlsx_io import write_xlsx

MANIFEST_COLUMNS = ["day", "position", "slide_id", "master_object_id", "deck_object_id", "title", "summary",
                    "keywords", "source", "status", "domain", "domain_match", "client_refs", "adaptation_needed",
                    "proposal", "est_minutes", "kind"]


def describe_proposal(a):
    parts = []
    if a.get("proposal"):
        parts.append(a["proposal"])
    if a.get("alternative_slide_id"):
        parts.append(f"swap for {a['alternative_slide_id']}")
    elif a.get("alternatives"):
        parts.append("alternatives: " + ", ".join(a["alternatives"]))
    return "; ".join(parts)


def bullet(lines, empty="None."):
    return "\n".join(f"- {line}" for line in lines) if lines else empty


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--qa", nargs="*", default=[])
    parser.add_argument("--snapshot")
    parser.add_argument("--by", required=True, help="who ran the build")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    plan = load_json_loose(args.plan)
    state = load_json_loose(args.state)
    snap = load_snapshot(args.snapshot)
    index = slides_by_id(snap)
    qa = {q["day"]: q for q in (load_json_loose(p) for p in args.qa)}
    adapt, proposal = {}, {}
    for a in plan.get("adaptations", []):
        adapt.setdefault((a["day"], a["slide_id"]), []).append(a["what"])
        text = describe_proposal(a)
        if text:
            proposal.setdefault((a["day"], a["slide_id"]), []).append(text)

    rows, deck_rows = [], []
    for day in plan["days"]:
        number = day["day"]
        order = deck_order(plan, number)
        copy = state["days"].get(str(number), {})
        for position, entry in enumerate(order, 1):
            if entry["kind"] == "generated":
                rows.append({"day": number, "position": position, "deck_object_id": entry["object_id"],
                             "master_object_id": entry["source_object_id"], "title": entry["template"],
                             "kind": "generated", "status": "generated"})
                continue
            row = index.get(entry["slide_id"], {})
            source = " p".join(filter(None, [str(row.get("source_deck") or ""), str(row.get("source_page") or "")]))
            rows.append({"day": number, "position": position, "slide_id": entry["slide_id"],
                         "master_object_id": entry["object_id"], "deck_object_id": entry["object_id"],
                         "title": row.get("title", ""), "summary": row.get("summary", ""),
                         "keywords": ", ".join(row.get("topics", [])), "source": source or "master",
                         "status": entry.get("status") or row.get("status", ""),
                         "domain": row.get("domain", ""), "domain_match": domain_match(row, plan.get("domain")),
                         "client_refs": ", ".join(row.get("client_terms", [])) or row.get("client_refs", ""),
                         "adaptation_needed": "; ".join(adapt.get((number, entry["slide_id"]), [])),
                         "proposal": "; ".join(proposal.get((number, entry["slide_id"]), [])),
                         "est_minutes": row.get("est_minutes", ""), "kind": "slide"})
        q = qa.get(number)
        qa_cell = "not run" if not q else ("deliverable" if q["deliverable"] else "NOT deliverable")
        link = f"[{copy.get('title') or 'deck'}]({copy.get('url')})" if copy.get("url") else copy.get(
            "presentation_id", "not built")
        deck_rows.append(f"| {number} | {link} | {len(order)} | "
                         f"{sum(1 for e in order if e['kind'] == 'generated')} | "
                         f"{sum(1 for e in order if e.get('banner'))} | {qa_cell} |")

    findings = [dict(f, day=d) for d, q in qa.items() for f in q["findings"]]
    blocking = [f"Day {f['day']}" + (f" slide {f['position']}" if f["position"] else "") + f": {f['message']}"
                for f in findings if f["severity"] == "blocking"]
    flag_rows = [[f["severity"], f["check"], f.get("day") or "", f.get("item_id") or "", f.get("slide_id") or "",
                  f["message"]] for f in plan["flags"]]
    flag_rows += [[f["severity"], f["check"], f["day"], "", f.get("object_id") or "", f["message"]]
                  for f in findings]
    adaptation_rows = [[a["day"], a["slide_id"], a["kind"], a["what"], describe_proposal(a)]
                       for a in plan.get("adaptations", [])]

    built_at = now_iso()
    tabs = [("Manifest", MANIFEST_COLUMNS, rows),
            ("Flags", ["severity", "check", "day", "item_id", "slide_or_object", "message"], flag_rows),
            ("Adaptations", ["day", "slide_id", "kind", "what", "proposal"], adaptation_rows)]
    manifest_path = os.path.join(args.out_dir, f"{plan['training_id']}_{plan['build_version']}_manifest.xlsx")
    atomic_write(manifest_path, write_xlsx(tabs))

    deliverable = all(q["deliverable"] for q in qa.values()) and len(qa) == len(plan["days"])
    coverage = [f"Day {d['day']} {i['item_id']} {i['title']}: {i['rating']}, {len(i['slides'])} slides"
                + (f"; near-misses {', '.join(i['near_misses'])}" if i.get("near_misses") else "")
                for d in plan["days"] for i in d["items"]]
    pictures = [f["message"] for f in findings if f["check"] == "unchecked_screenshot"]
    open_items = [f"{a['slide_id']} (day {a['day']}): {a['what']}" for a in plan.get("adaptations", [])
                  if not a.get("proposal") and not a.get("alternative_slide_id")]
    if len(qa) < len(plan["days"]):
        open_items.append(f"QA ran on {len(qa)} of {len(plan['days'])} days")
    approved = plan.get("approved") or {}
    with open(os.path.join(PLUGIN_ROOT, "templates", "build_report.md"), encoding="utf-8") as fh:
        template = fh.read()
    report = template.format(
        training_id=plan["training_id"], build_version=plan["build_version"], built_at=built_at, built_by=args.by,
        plan_hash=plan.get("plan_hash", ""), approved_by=approved.get("by", "?"), approved_at=approved.get("at", "?"),
        master_id=plan["master"]["id"], master_modified=plan["master"].get("modifiedTime"),
        snapshot_hash=plan.get("snapshot_hash", ""), snapshot_synced_at=plan.get("snapshot_synced_at", ""),
        status_line=("**Deliverable** after trainer review." if deliverable else
                     "**Not deliverable**: blocking findings or QA missing (see below)."),
        deck_rows="\n".join(deck_rows),
        blocking=bullet(blocking),
        plan_flags=bullet([f"{f['severity']}: {f['message']}" for f in plan["flags"]]),
        coverage=bullet(coverage),
        replacements=bullet([f"`{k}` → {v}" for k, v in plan.get("client_tokens", {}).items()]
                            + ["agenda and divider tokens filled from the spec"]),
        adaptations=bullet([f"Day {a['day']} {a['slide_id']} ({a['kind']}): {a['what']}"
                            + (f" → {describe_proposal(a)}" if describe_proposal(a) else "")
                            for a in plan.get("adaptations", [])]),
        pictures=bullet(pictures),
        open_items=bullet(open_items))
    report_path = os.path.join(args.out_dir, f"{plan['training_id']}_{plan['build_version']}_build_report.md")
    atomic_write(report_path, report)

    print(f"manifest: {manifest_path} ({len(rows)} rows)")
    print(f"report: {report_path} ({'deliverable' if deliverable else 'NOT deliverable'})")
    print("Build log row (append to the index Sheet's Build log tab):")
    print("\t".join([f"{plan['training_id']}_{plan['build_version']}", plan["training_id"], built_at, args.by,
                     plan.get("plan_hash", ""), str(len(plan["days"])),
                     "deliverable" if deliverable else "blocked"]))


if __name__ == "__main__":
    main()
