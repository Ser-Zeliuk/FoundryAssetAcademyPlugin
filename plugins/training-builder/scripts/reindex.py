#!/usr/bin/env python3
"""Compare the freshly extracted library with the last commit and update slide statuses.

Run after extract.py, inside the git repository:

    python3 reindex.py --library library/            # update statuses, print report
    python3 reindex.py --library library/ --dry-run  # report only
    python3 reindex.py --library library/ --check    # validate headers only

Groups every slide in deck.yaml or slides/ into:
  new        no committed version yet           -> status draft
  changed    body differs from the last commit  -> status changed (other header fields kept)
  unchanged  body identical                     -> untouched
  retired    file exists but slide left master  -> status retired

Slides hidden or unhidden in the master since the last commit are listed under
`hidden_changed`; that alone does not change their status.

The report lists the slides Claude must draft (new) or re-check (changed). The
script never ranks, drops or drafts anything itself.

Exit codes: 0 ok; 1 --check found problems; 2 bad setup (not a git repo, no deck.yaml).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slidefile  # noqa: E402


def git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def committed(repo: Path, rel: str) -> tuple[dict, str] | None:
    """(header, body) of the slide file in HEAD, or None if it was never committed."""
    res = git("show", f"HEAD:{rel}", cwd=repo)
    if res.returncode != 0:
        return None
    return slidefile.split(res.stdout)


def load_terms(lib: Path) -> list[str]:
    path = lib / "config" / "client_terms.yaml"
    if not path.exists():
        return []
    return [str(t) for t in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("terms", []) if t]


def term_hits(lib: Path, oids: list[str], terms: list[str]) -> dict[str, list[str]]:
    """Client terms found (case-insensitive) in each slide's header title/notes and extracted body."""
    hits = {}
    for oid in oids:
        header, body = slidefile.read(lib / "slides" / f"{oid}.md")
        haystack = " ".join([str(header.get("title", "")), body]).lower()
        found = sorted({t for t in terms if t.lower() in haystack})
        if found:
            hits[oid] = found
    return hits


def check_headers(lib: Path, deck_ids: set[str]) -> list[str]:
    schema = yaml.safe_load((lib / "config" / "schema.yaml").read_text(encoding="utf-8"))
    required, enums = schema.get("required", []), schema.get("enums", {})
    problems, seen = [], {}
    for path in sorted((lib / "slides").glob("*.md")):
        oid = path.stem
        header, _ = slidefile.read(path)
        status = header.get("status")
        if status not in enums.get("status", []):
            problems.append(f"{oid}: status '{status}' not in {enums.get('status')}")
        if status == "retired":
            continue
        sid = header.get("slide_id")
        if sid:
            if sid in seen:
                problems.append(f"{oid}: slide_id {sid} also used by {seen[sid]}")
            seen[sid] = oid
        if status == "valid":
            missing = [f for f in required if header.get(f) in (None, "", [])]
            if missing:
                problems.append(f"{oid}: valid but missing {', '.join(missing)}")
            if not header.get("validated_by") or not header.get("last_validated"):
                problems.append(f"{oid}: valid but no validated_by / last_validated")
        for field, allowed in enums.items():
            if field == "status" or field not in header or header[field] in (None, ""):
                continue
            values = header[field] if isinstance(header[field], list) else [header[field]]
            bad = [v for v in values if v not in allowed]
            if bad:
                problems.append(f"{oid}: {field} has {bad}, allowed {allowed}")
    live = [p.stem for p in sorted((lib / "slides").glob("*.md"))
            if slidefile.read(p)[0].get("status") != "retired"]
    for oid, found in term_hits(lib, live, load_terms(lib)).items():
        problems.append(f"{oid}: client terms {found}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--library", required=True)
    ap.add_argument("--dry-run", action="store_true", help="report only, change no files")
    ap.add_argument("--check", action="store_true", help="validate headers only")
    args = ap.parse_args()

    lib = Path(args.library).resolve()
    top = git("rev-parse", "--show-toplevel", cwd=lib)
    if top.returncode != 0:
        print("ERROR: library is not inside a git repository", file=sys.stderr)
        return 2
    repo = Path(top.stdout.strip())
    deck_path = lib / "deck.yaml"
    if not deck_path.exists():
        print("ERROR: no deck.yaml; run extract.py first", file=sys.stderr)
        return 2
    deck = yaml.safe_load(deck_path.read_text(encoding="utf-8")) or {}
    deck_ids = [s["id"] for s in deck.get("slides", [])]

    if args.check:
        problems = check_headers(lib, set(deck_ids))
        for p in problems:
            print(p)
        print(f"# check: {len(problems)} problem(s)")
        return 1 if problems else 0

    groups = {"new": [], "changed": [], "unchanged": [], "retired": []}
    hidden_changed = []
    for oid in deck_ids:
        path = lib / "slides" / f"{oid}.md"
        rel = path.relative_to(repo).as_posix()
        header, body = slidefile.read(path)
        old = committed(repo, rel)
        if old is None:
            groups["new"].append(oid)
            if not args.dry_run:
                header = {"master_object_id": header.get("master_object_id") or oid,
                          "status": header.get("status") or "draft",
                          **{k: v for k, v in header.items() if k not in ("master_object_id", "status")}}
                slidefile.write(path, header, body)
            continue
        old_header, old_body = old
        if "hidden" in old_header and old_header["hidden"] != header.get("hidden"):
            hidden_changed.append(oid)
        if old_body.strip() != body.strip() or header.get("status") == "retired":
            groups["changed"].append(oid)
            if not args.dry_run:
                header["status"] = "changed"
                slidefile.write(path, header, body)
        else:
            groups["unchanged"].append(oid)

    in_deck = set(deck_ids)
    for path in sorted((lib / "slides").glob("*.md")):
        if path.stem in in_deck:
            continue
        header, body = slidefile.read(path)
        if header.get("status") != "retired":
            groups["retired"].append(path.stem)
            if not args.dry_run:
                header["status"] = "retired"
                slidefile.write(path, header, body)

    # Unchanged slides that still miss an index entry (e.g. an earlier run stopped halfway).
    # Unchanged slides still waiting for review from an earlier run.
    undrafted, pending_review = [], []
    for oid in groups["unchanged"]:
        header, _ = slidefile.read(lib / "slides" / f"{oid}.md")
        if header.get("status") in (None, "draft") and not header.get("summary"):
            undrafted.append(oid)
        elif header.get("status") in ("draft", "changed"):
            pending_review.append(oid)

    report = {
        "master": deck.get("title"),
        "revision_id": deck.get("revision_id"),
        "slides_in_master": len(deck_ids),
        "counts": {k: len(v) for k, v in groups.items()},
        "to_draft": groups["new"] + undrafted,
        "to_recheck": groups["changed"],
        "retired": groups["retired"],
        "hidden_changed": hidden_changed,
        "pending_review": pending_review,
        "client_term_hits": term_hits(lib, groups["new"] + groups["changed"], load_terms(lib)),
        "dry_run": args.dry_run,
    }
    print(f"# {report['slides_in_master']} slides in master; "
          + ", ".join(f"{k} {v}" for k, v in report["counts"].items())
          + f"; {sum(1 for s in deck.get('slides', []) if s.get('hidden'))} hidden"
          + (f"; {len(hidden_changed)} hidden or unhidden" if hidden_changed else "")
          + (f"; {len(undrafted)} unchanged but never drafted" if undrafted else ""))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
