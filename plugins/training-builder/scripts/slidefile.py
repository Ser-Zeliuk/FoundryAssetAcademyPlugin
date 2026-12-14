"""Read and write library slide files: YAML header (the index entry) + extracted body.

A slide file looks like:

    ---
    slide_id: PIP-014
    status: valid
    ...
    ---
    <!-- extracted from the master: do not edit below this line -->
    ## Title
    ...

The header belongs to people and Claude, except three fields the scripts set:
`master_object_id`, `status` (draft/changed/retired) and `hidden`. The body
belongs to extract.py and is overwritten on every extraction.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

BODY_MARKER = "<!-- extracted from the master: do not edit below this line -->"


def split(text: str) -> tuple[dict, str]:
    """Return (header dict, body) for a slide file's text."""
    header: dict = {}
    body = text
    if text.startswith("---\n---\n"):
        body = text[8:]
    elif text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            header = yaml.safe_load(text[4:end]) or {}
            body = text[end + 5:]
    if BODY_MARKER in body:
        body = body.split(BODY_MARKER, 1)[1]
    return header, body.lstrip("\n")


def join(header: dict, body: str) -> str:
    head = yaml.safe_dump(header, sort_keys=False, allow_unicode=True, width=100).rstrip("\n") if header else ""
    return f"---\n{head}\n---\n{BODY_MARKER}\n{body.rstrip()}\n".replace("---\n\n---", "---\n---")


def read(path: Path) -> tuple[dict, str]:
    return split(path.read_text(encoding="utf-8"))


def write(path: Path, header: dict, body: str) -> None:
    path.write_text(join(header, body), encoding="utf-8")


def body_hash(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:16]
