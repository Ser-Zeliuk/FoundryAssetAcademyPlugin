"""Walk Google Slides REST `Presentation` JSON (as returned by read_presentation).

Every surface the X1 scan of unit8-slide-changer covers that the Slides API
exposes: shape text, table cells, speaker notes, alt text (title and
description), hyperlinks. Groups are walked recursively. Chart labels live in
the linked Sheet and are not visible here; pictures are counted, not read.
"""

from ftb_common import EXIT_BAD_INPUT, canonical_hash, fail, load_json_loose


def load_presentations(paths):
    """Load one or more read_presentation results; return (presentation_meta, slides in order, deduped).

    Layouts and masters (where footers and logos live) are kept in meta["other_pages"] as (kind, page).
    """
    meta, slides, seen = {"other_pages": []}, [], set()
    for path in paths:
        data = load_json_loose(path)
        if not isinstance(data, dict) or "slides" not in data:
            fail(EXIT_BAD_INPUT, f"{path} is not a Presentation JSON (no 'slides' key). "
                                 "Save the raw read_presentation result, with slides in the field mask")
        for key in ("presentationId", "revisionId", "title"):
            if data.get(key) and key not in meta:
                meta[key] = data[key]
        for kind in ("layouts", "masters"):
            for page in data.get(kind) or []:
                if page.get("objectId") and page["objectId"] not in seen:
                    seen.add(page["objectId"])
                    meta["other_pages"].append((kind[:-1], page))
        for slide in data["slides"]:
            if slide.get("objectId") and slide["objectId"] not in seen:
                seen.add(slide["objectId"])
                slides.append(slide)
    return meta, slides


def _text_of(text_obj):
    parts, links = [], []
    for el in (text_obj or {}).get("textElements", []):
        run = el.get("textRun") or el.get("autoText")
        if run and run.get("content"):
            parts.append(run["content"])
            url = (run.get("style") or {}).get("link", {}).get("url")
            if url:
                links.append(url)
    return "".join(parts), links


def iter_elements(elements):
    for el in elements or []:
        yield el
        group = el.get("elementGroup")
        if group:
            yield from iter_elements(group.get("children"))


def element_surfaces(el):
    """Yield (surface, text) for one page element (not recursing into groups)."""
    for key in ("title", "description"):
        if el.get(key):
            yield "alt_text", el[key]
    shape = el.get("shape")
    if shape:
        text, links = _text_of(shape.get("text"))
        if text.strip():
            yield "text", text
        for url in links:
            yield "link", url
    table = el.get("table")
    if table:
        for row in table.get("tableRows", []):
            for cell in row.get("tableCells", []):
                text, links = _text_of(cell.get("text"))
                if text.strip():
                    yield "table", text
                for url in links:
                    yield "link", url
    image = el.get("image")
    if image and image.get("sourceUrl"):
        yield "link", image["sourceUrl"]


def notes_text(slide):
    notes = (slide.get("slideProperties") or {}).get("notesPage") or {}
    speaker_id = (notes.get("notesProperties") or {}).get("speakerNotesObjectId")
    texts = []
    for el in iter_elements(notes.get("pageElements")):
        if speaker_id and el.get("objectId") != speaker_id:
            continue
        text, _ = _text_of((el.get("shape") or {}).get("text"))
        if text.strip():
            texts.append(text)
    return "\n".join(texts).strip()


def slide_surfaces(slide):
    """Yield (surface, element_object_id, text) for everything readable on a slide and its notes."""
    for el in iter_elements(slide.get("pageElements")):
        for surface, text in element_surfaces(el):
            yield surface, el.get("objectId", ""), text
    notes = notes_text(slide)
    if notes:
        yield "notes", "", notes


def slide_title(slide):
    first = ""
    for el in iter_elements(slide.get("pageElements")):
        shape = el.get("shape") or {}
        text, _ = _text_of(shape.get("text"))
        text = " ".join(text.split())
        if not text:
            continue
        if (shape.get("placeholder") or {}).get("type") in ("TITLE", "CENTERED_TITLE"):
            return text
        first = first or text
    return first[:120]


def image_count(slide):
    return sum(1 for el in iter_elements(slide.get("pageElements")) if "image" in el)


def is_hidden(slide):
    return bool((slide.get("slideProperties") or {}).get("isSkipped"))


def content_hash(slide):
    """Fingerprint of what a slide says: element IDs, all text surfaces, picture identity and size, notes.

    Moving or restyling a box does not change it; editing text, notes, alt text or links, adding or
    removing an element, or swapping a picture for one of another size does. A picture replaced in
    place at the same size is not detected (the Slides API exposes no stable image fingerprint).
    Computed only from fields in the text-extraction mask, so extract and build reads agree.
    """
    parts = []
    for el in iter_elements(slide.get("pageElements")):
        entry = [el.get("objectId", "")]
        entry += [f"{surface}:{' '.join(text.split())}" for surface, text in element_surfaces(el)]
        if "image" in el:
            size = el.get("size") or {}
            entry.append("image:%s:%s" % ((size.get("width") or {}).get("magnitude"),
                                          (size.get("height") or {}).get("magnitude")))
        parts.append(entry)
    parts.append(["notes", " ".join(notes_text(slide).split())])
    return canonical_hash(parts)
