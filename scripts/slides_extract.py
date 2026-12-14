#!/usr/bin/env python3
"""Extract per-slide facts from the master deck (read_presentation results).

    # tool calls first: read the master with a field mask, in chunks if the result is large,
    # saving each result in deck order, e.g. .ftb/extract/chunk_01.json, chunk_02.json …
    python3 scripts/slides_extract.py .ftb/extract/chunk_*.json \
        --out .ftb/extract/extract.json --report .ftb/extract/cleanup.md

Per slide: object ID, position, content_hash (fingerprint used by /reindex and /build),
title, text, speaker notes, notes_tag ([[PIP-014]]),
curation markers left on the slide ("used", "ID n"/"ID new-n", "Backup"),
placeholders, client-registry hits per surface, picture count, hidden flag.
It reads only; the cleanup report lists what a maintainer must fix in the master.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import os
import re

from ftb_common import (NOTES_TAG_RE, PLACEHOLDER_RE, SEED_REGISTRY, atomic_write, current_index_path, load_index,
                        now_iso, write_json)
from slides_json import (content_hash, image_count, is_hidden, load_presentations, notes_text, slide_surfaces,
                         slide_title)

USED_RE = re.compile(r"^\W*used\W*$", re.IGNORECASE)
BACKUP_RE = re.compile(r"\bbackup\b", re.IGNORECASE)
ID_LABEL_RE = re.compile(r"\bID\s*:?\s*(?:new\s*-?\s*)?\d+\b")
SHORT = 30  # a marker is a short element; longer text that merely mentions "backup" is content


def registry_terms(path=None):
    terms = {term: (kind, client) for term, kind, client in SEED_REGISTRY}
    path = path or current_index_path()
    for row in load_index(path).get("client_registry", []) if os.path.exists(path) else []:
        terms[str(row["term"])] = (row.get("kind", ""), row.get("client", ""))
    return terms


def term_hits(text, terms):
    """Registry terms found in text, case-insensitive; spellings that differ only by case count once."""
    hits, seen = [], set()
    for term in terms:
        if term.lower() not in seen and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.IGNORECASE):
            seen.add(term.lower())
            hits.append(term)
    return hits


def extract_slide(slide, position, terms):
    markers, body, placeholders, hits = [], [], [], []
    for surface, element_id, text in slide_surfaces(slide):
        stripped = " ".join(text.split())
        if surface == "text" and len(stripped) <= SHORT:
            kind = ("used" if USED_RE.match(stripped) else
                    "backup" if BACKUP_RE.search(stripped) else
                    "id_label" if ID_LABEL_RE.search(stripped) else None)
            if kind:
                markers.append({"kind": kind, "element_id": element_id, "text": stripped})
                continue
        if surface in ("text", "table"):
            body.append(text.strip())
            for match in ID_LABEL_RE.findall(text):
                markers.append({"kind": "id_label", "element_id": element_id, "text": match})
        for token in PLACEHOLDER_RE.findall(text):
            if token not in placeholders:
                placeholders.append(token)
        for term in term_hits(text, terms):
            hits.append({"term": term, "surface": surface, "element_id": element_id})
    notes = notes_text(slide)
    first_line = notes.splitlines()[0] if notes else ""
    tag = NOTES_TAG_RE.search(first_line)
    return {
        "position": position,
        "master_object_id": slide["objectId"],
        "content_hash": content_hash(slide),
        "title": slide_title(slide),
        "text": "\n".join(body),
        "notes": notes,
        "notes_tag": tag.group(1) if tag else "",
        "markers": markers,
        "placeholders": placeholders,
        "registry_hits": hits,
        "images": image_count(slide),
        "hidden": is_hidden(slide),
    }


def page_hits(meta, terms):
    """Registry hits on layouts and masters: they reach every slide that uses them."""
    hits = []
    for kind, page in meta.get("other_pages", []):
        for surface, element_id, text in slide_surfaces(page):
            for term in term_hits(text, terms):
                hits.append({"term": term, "page": f"{kind} {page['objectId']}", "surface": surface,
                             "element_id": element_id})
    return hits


def cleanup_report(meta, rows, deck_hits=()):
    lines = [f"# Master cleanup list: {meta.get('title', '')}", "",
             f"Extracted {now_iso()} from presentation `{meta.get('presentationId', '')}` "
             f"(revision `{meta.get('revisionId', '')}`), {len(rows)} slides. "
             "This list is for the maintainer: nothing was changed in the master.", ""]
    lines += [f"## Client terms on layouts and masters ({len(deck_hits)})", ""]
    lines += [f"- {h['page']}: {h['term']} in {h['surface']} (element {h['element_id']})" for h in deck_hits]
    lines.append("")
    sections = [
        ("Client registry hits (rule I-7: the index marks these client_refs=yes until sanitised)",
         lambda r: [f"{h['term']} in {h['surface']}" for h in r["registry_hits"]]),
        ("Curation markers to move into index fields and delete from the slide",
         lambda r: [f"{m['kind']}: \"{m['text']}\" (element {m['element_id']})" for m in r["markers"]]),
        ("Placeholders (convert `<client …>` to `[Client]`-style tokens)",
         lambda r: r["placeholders"]),
        ("Slides with pictures (need a visual check; a text scan cannot see names in screenshots)",
         lambda r: [f"{r['images']} picture(s)"] if r["images"] else []),
    ]
    for heading, items in sections:
        hit_rows = [(r, items(r)) for r in rows if items(r)]
        lines += [f"## {heading} ({len(hit_rows)} slides)", ""]
        for row, found in hit_rows:
            lines.append(f"- Slide {row['position']} `{row['master_object_id']}` {row['title'][:60]}: "
                         + "; ".join(found))
        lines.append("")
    untagged = [r for r in rows if not r["notes_tag"]]
    lines += [f"## Slides without a notes_tag ({len(untagged)})", "",
              "Add `[[XXX-nnn]]` as the first line of speaker notes once slide_ids are reviewed.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("chunks", nargs="+", help="read_presentation results, in deck order")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", help="write the maintainer cleanup list (markdown)")
    parser.add_argument("--index", help="index whose client registry to scan against (default .ftb/index/current.json)")
    args = parser.parse_args()

    meta, slides = load_presentations(args.chunks)
    terms = registry_terms(args.index)
    rows = [extract_slide(slide, i, terms) for i, slide in enumerate(slides, 1)]
    deck_hits = page_hits(meta, terms)
    meta = {k: v for k, v in meta.items() if k != "other_pages"}

    counts = {
        "slides": len(rows),
        "hidden": sum(r["hidden"] for r in rows),
        "used_markers": sum(1 for r in rows for m in r["markers"] if m["kind"] == "used"),
        "id_labels": sum(1 for r in rows for m in r["markers"] if m["kind"] == "id_label"),
        "backup_labels": sum(1 for r in rows for m in r["markers"] if m["kind"] == "backup"),
        "slides_with_placeholders": sum(1 for r in rows if r["placeholders"]),
        "placeholders": sum(len(r["placeholders"]) for r in rows),
        "slides_with_registry_hits": sum(1 for r in rows if r["registry_hits"]),
        "layout_master_hits": len(deck_hits),
        "slides_with_pictures": sum(1 for r in rows if r["images"]),
        "slides_with_notes_tag": sum(1 for r in rows if r["notes_tag"]),
    }
    write_json(args.out, {"presentation": meta, "extracted_at": now_iso(), "counts": counts,
                          "deck_hits": deck_hits, "slides": rows})
    if args.report:
        atomic_write(args.report, cleanup_report(meta, rows, deck_hits))
    for key, value in counts.items():
        print(f"{key}: {value}")
    print(f"extract: {args.out}" + (f", report: {args.report}" if args.report else ""))


if __name__ == "__main__":
    main()
