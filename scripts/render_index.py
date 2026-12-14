#!/usr/bin/env python3
"""Render an index version as readable markdown (the body of the "Slide index vNNN" Doc).

    python3 scripts/render_index.py [--index .ftb/index/current.json] --out .ftb/index/index.md

One table per module in deck order, then slides without a module, then retired
slides. Each title links to the slide in the version's release deck, the frozen
copy the entry describes.

Exit codes: 0 ok, 2 bad input.
"""

import argparse

from ftb_common import atomic_write, load_index


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def row_line(row, deck):
    flags = []
    if row["client_refs"]:
        flags.append("client refs: " + ", ".join(row["client_refs"]))
    if row["domain_specific"]:
        flags.append(f"domain: {row['domain'] or '?'}")
    if row["depth"] and row["depth"] != "core":
        flags.append(row["depth"])
    if row["generated"]:
        flags.append(f"template: {row['template_kind']}")
    if row["status"] not in ("valid", "retired"):
        flags.append(row["status"])
    link = f"https://docs.google.com/presentation/d/{deck}/edit#slide=id.{row['master_object_id']}"
    return (f"| {row['position']} | `{row['slide_id']}` | [{cell(row['title'])}]({link}) | {row['level']} | "
            f"{row['slide_type']} | {row['est_minutes']} | {cell(', '.join(row['topics']))} | "
            f"{cell('; '.join(flags))} |")


def render(snap):
    deck = (snap.get("release") or {}).get("deck_id") or snap.get("master_deck_id", "")
    live = [r for r in snap["slides"] if r["status"] != "retired"]
    retired = [r for r in snap["slides"] if r["status"] == "retired"]
    header = ["| # | slide | title | level | type | min | topics | flags |", "|---|---|---|---|---|---|---|---|"]
    out = [f"## The index (v{snap['version']:03d})", "",
           f"{len(live)} live slides, {len(retired)} retired · "
           f"{sum(1 for r in live if r['client_refs'])} with client references · "
           f"{sum(1 for r in live if r['domain_specific'])} domain-specific", ""]
    placed = set()
    for module in snap.get("modules", []):
        module_id = module.get("module_id")
        rows = [r for r in live if module_id in r["modules"]]
        if not rows:
            continue
        out += [f"### {module_id} {module.get('name', '')} ({len(rows)})", ""] + header
        out += [row_line(r, deck) for r in rows] + [""]
        placed.update(r["slide_id"] for r in rows)
    rest = [r for r in live if r["slide_id"] not in placed]
    if rest:
        out += [f"### No module ({len(rest)})", ""] + header + [row_line(r, deck) for r in rest] + [""]
    if retired:
        out += [f"### Retired ({len(retired)})", ""]
        out += [f"- `{r['slide_id']}` {r['title']} (retired {r['retired_at']})" for r in retired] + [""]
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", help="index version file (default .ftb/index/current.json)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    snap = load_index(args.index)
    atomic_write(args.out, render(snap))
    print(f"index v{snap['version']:03d}: {len(snap['slides'])} slides -> {args.out}")


if __name__ == "__main__":
    main()
