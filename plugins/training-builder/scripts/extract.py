#!/usr/bin/env python3
"""Turn a Google Slides presentation (JSON from presentations.get) into library files.

Usage:
    python3 extract.py --presentation master.json --library library/

Writes one file per slide, library/slides/<objectId>.md, and library/deck.yaml
(slide order + master revision). Existing headers are kept; only bodies and the
script-owned `hidden` field (the slide is skipped in the master) are rewritten.
Hiding or unhiding a slide does not change its body, so it never makes a slide
`changed`. Slides that left the master are NOT deleted here: reindex.py marks
them retired, so their history stays traceable.

The input can come from the Google Slides connector (read_presentation) or from
fetch_presentation.py. This script never touches the network.

Exit codes: 0 ok, 2 bad input. Nothing is written on failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slidefile  # noqa: E402

TITLE_TYPES = {"TITLE", "CENTERED_TITLE"}


def text_of(shape_or_cell: dict) -> str:
    """Concatenate text runs of a shape's or table cell's text."""
    parts = []
    for el in (shape_or_cell.get("text") or {}).get("textElements", []):
        run = el.get("textRun")
        if run:
            parts.append(run.get("content", ""))
    return "".join(parts).strip()


def walk(elements: list, out_text: list, out_sig: list, titles: list) -> None:
    """Collect text, an element signature and title candidates, recursing into groups."""
    for el in elements or []:
        oid = el.get("objectId", "?")
        if "shape" in el:
            shape = el["shape"]
            txt = text_of(shape)
            ph = (shape.get("placeholder") or {}).get("type")
            out_sig.append(f"shape {oid}")
            if txt:
                if ph in TITLE_TYPES:
                    titles.append(txt)
                else:
                    out_text.append(txt)
        elif "table" in el:
            table = el["table"]
            out_sig.append(f"table {oid} {table.get('rows', '?')}x{table.get('columns', '?')}")
            for row in table.get("tableRows", []):
                cells = [text_of(c) for c in row.get("tableCells", [])]
                if any(cells):
                    out_text.append(" | ".join(cells))
        elif "image" in el:
            out_sig.append(f"image {oid}")
        elif "elementGroup" in el:
            out_sig.append(f"group {oid}")
            walk(el["elementGroup"].get("children", []), out_text, out_sig, titles)
        elif "line" in el:
            out_sig.append(f"line {oid}")
        elif "video" in el:
            out_sig.append(f"video {oid}")
        elif "sheetsChart" in el:
            out_sig.append(f"chart {oid}")
        else:
            out_sig.append(f"other {oid}")


def notes_of(slide: dict) -> str:
    notes_page = (slide.get("slideProperties") or {}).get("notesPage") or {}
    speaker_id = (notes_page.get("notesProperties") or {}).get("speakerNotesObjectId")
    for el in notes_page.get("pageElements", []):
        if el.get("objectId") == speaker_id and "shape" in el:
            return text_of(el["shape"])
    return ""


def render(slide: dict, position: int) -> tuple[str, str]:
    """Return (title, markdown body) for one slide."""
    text, sig, titles = [], [], []
    walk(slide.get("pageElements", []), text, sig, titles)
    title = titles[0] if titles else (text[0].splitlines()[0] if text else "(no title)")
    lines = [f"## {title}", ""]
    if text:
        lines += [t for block in text for t in (block, "")]
    notes = notes_of(slide)
    lines += ["### Speaker notes", "", notes or "(none)", "", "### Elements", ""]
    lines += [f"- {s}" for s in sig] or ["- (none)"]
    return title, "\n".join(lines)


def with_hidden(header: dict, hidden: bool) -> dict:
    """Return the header with `hidden` set, placed right after `status`."""
    out = {}
    for key, value in header.items():
        if key == "hidden":
            continue
        out[key] = value
        if key == "status":
            out["hidden"] = hidden
    out.setdefault("hidden", hidden)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--presentation", required=True, help="presentations.get JSON file")
    ap.add_argument("--library", required=True, help="library folder (holds deck.yaml and slides/)")
    args = ap.parse_args()

    try:
        pres = json.loads(Path(args.presentation).read_text(encoding="utf-8"))
        slides = pres["slides"]
    except (OSError, ValueError, KeyError) as e:
        print(f"ERROR: cannot read presentation JSON: {e}", file=sys.stderr)
        return 2

    lib = Path(args.library)
    out_dir = lib / "slides"
    rendered = []
    for pos, slide in enumerate(slides, start=1):
        oid = slide.get("objectId")
        if not oid:
            print(f"ERROR: slide at position {pos} has no objectId", file=sys.stderr)
            return 2
        title, body = render(slide, pos)
        hidden = bool((slide.get("slideProperties") or {}).get("isSkipped"))
        rendered.append((oid, pos, title, body, hidden))

    # All input checked: now write.
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for oid, pos, title, body, hidden in rendered:
        path = out_dir / f"{oid}.md"
        header, old_body = slidefile.read(path) if path.exists() else ({}, None)
        if old_body is not None and old_body.strip() == body.strip() and header.get("hidden") == hidden:
            continue
        slidefile.write(path, with_hidden(header, hidden), body)
        written += 1

    deck = {
        "presentation_id": pres.get("presentationId"),
        "title": pres.get("title"),
        "revision_id": pres.get("revisionId"),
        "slides": [{"id": oid, "position": pos, "title": title, "hidden": hidden}
                   for oid, pos, title, _, hidden in rendered],
    }
    (lib / "deck.yaml").write_text(yaml.safe_dump(deck, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    print(f"extracted {len(rendered)} slides from '{pres.get('title')}' (revision {pres.get('revisionId')}); "
          f"{sum(r[4] for r in rendered)} hidden; {written} slide files written or updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
