#!/usr/bin/env python3
"""Validate a curriculum spec (YAML) and lay out each day's timetable.

    python3 scripts/spec_check.py curriculum_spec.yaml [--index .ftb/index/current.json] \
        --out .ftb/<training>/spec.json

Output: the normalised spec with item IDs (d1-i01 …), computed start/end per item
and break, spec_hash (of the parsed YAML, so whitespace edits do not change it),
topic resolution against the Topics tab (synonyms included) and timing warnings.
Day frame defaults follow rule A-4 (Thresholds tab).

Exit codes: 0 ok (warnings allowed), 2 bad input.
"""

import argparse
import os
import sys

from ftb_common import (BLOCKS, EXIT_BAD_INPUT, LEVELS, canonical_hash, current_index_path, fail, load_index,
                        thresholds, write_json)

try:
    import yaml
except ImportError:
    yaml = None


def minutes_of(hhmm):
    try:
        hours, minutes = str(hhmm).split(":")
        return int(hours) * 60 + int(minutes)
    except ValueError:
        fail(EXIT_BAD_INPUT, f"time {hhmm!r} is not HH:MM")


def hhmm(total):
    return f"{int(total) // 60:02d}:{int(total) % 60:02d}"


def topic_resolver(snap):
    index = {}
    for topic in (snap or {}).get("topics", []):
        tid = str(topic["topic_id"])
        for name in [tid, topic.get("label", "")] + list(topic.get("synonyms", [])):
            if name:
                index[str(name).strip().lower()] = tid
    return index


def default_breaks(limits):
    lunch = minutes_of(limits["lunch_start"])
    short = int(limits["break_minutes"])
    return [{"start": "10:30", "minutes": short, "label": "Break"},
            {"start": limits["lunch_start"], "minutes": int(limits["lunch_minutes"]), "label": "Lunch"},
            {"start": hhmm(lunch + int(limits["lunch_minutes"]) + 90), "minutes": short, "label": "Break"}]


def normalise(raw, snap):
    errors, warnings = [], []
    limits = thresholds(snap)
    training = raw.get("training") or {}
    for key in ("client", "level"):
        if not training.get(key):
            errors.append(f"training.{key} is required")
    level = str(training.get("level", "")).lower()
    if level and level not in LEVELS:
        errors.append(f"training.level {level!r} not in {LEVELS}")
    resolve = topic_resolver(snap)
    unresolved = set()

    days = []
    for d_index, day in enumerate(raw.get("days") or [], 1):
        number = int(day.get("day", d_index))
        start = minutes_of(day.get("start", limits["day_start"]))
        end = minutes_of(day.get("end", limits["day_end"]))
        breaks = sorted(day.get("breaks") or default_breaks(limits), key=lambda b: minutes_of(b["start"]))
        cursor, schedule, items = start, [], []
        pending = list(breaks)
        for i_index, item in enumerate(day.get("items") or [], 1):
            while pending and cursor >= minutes_of(pending[0]["start"]):
                brk = pending.pop(0)
                schedule.append({"kind": "break", "label": brk.get("label", "Break"), "start": hhmm(cursor),
                                 "end": hhmm(cursor + int(brk["minutes"])), "minutes": int(brk["minutes"])})
                cursor += int(brk["minutes"])
            item_id = item.get("id") or f"d{number}-i{i_index:02d}"
            block = str(item.get("block", "theory")).lower()
            if block not in BLOCKS:
                errors.append(f"{item_id}: block {block!r} not in {BLOCKS}")
            if not item.get("minutes"):
                errors.append(f"{item_id}: minutes required")
            topics, resolved = [str(t) for t in item.get("topics") or []], []
            for topic in topics:
                tid = resolve.get(topic.strip().lower())
                if tid:
                    resolved.append(tid)
                elif resolve:
                    unresolved.add(topic)
            planned = int(item.get("minutes") or 0)
            entry = {
                "kind": "item", "item_id": item_id, "title": item.get("title", ""), "block": block,
                "topics": topics, "topic_ids": sorted(set(resolved)), "planned_minutes": planned,
                "trainer": item.get("trainer", ""), "start": hhmm(cursor), "end": hhmm(cursor + planned),
                "include_above_level": bool(item.get("include_above_level", False)),
                "include_backup": bool(item.get("include_backup", False)),
                "notes": item.get("notes", ""),
            }
            cursor += planned
            schedule.append(entry)
            items.append(entry)
        for brk in pending:
            if minutes_of(brk["start"]) < end:
                schedule.append({"kind": "break", "label": brk.get("label", "Break"), "start": hhmm(cursor),
                                 "end": hhmm(cursor + int(brk["minutes"])), "minutes": int(brk["minutes"])})
                cursor += int(brk["minutes"])
        if cursor > end:
            warnings.append(f"day {number} runs to {hhmm(cursor)}, past its end {hhmm(end)} (A-3)")
        if not items:
            errors.append(f"day {number} has no agenda items")
        days.append({"day": number, "date": str(day.get("date", "")), "title": day.get("title", f"Day {number}"),
                     "start": hhmm(start), "end": hhmm(end), "computed_end": hhmm(cursor),
                     "schedule": schedule, "items": items})
    if not days:
        errors.append("no days in the spec")
    if unresolved:
        warnings.append("topics not in the Topics tab (map them to topic IDs or add synonyms): "
                        + ", ".join(sorted(unresolved)))

    spec = {
        "spec_hash": canonical_hash(raw),
        "training": {
            "client": training.get("client", ""),
            "id": training.get("id", ""),
            "level": level,
            "personas": [str(p).lower() for p in training.get("personas") or []],
            "domain": str(training.get("domain", "")).lower(),
            "mini_use_case": training.get("mini_use_case", ""),
            "exclude_topics": [str(t) for t in training.get("exclude_topics") or []],
            "client_tokens": {str(k): str(v) for k, v in (training.get("client_tokens") or {}).items()},
            "team": training.get("team") or [],
        },
        "days": days,
        "warnings": warnings,
    }
    return spec, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec")
    parser.add_argument("--index", help="index, to resolve topics and read thresholds (default .ftb/index/current.json)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if yaml is None:
        fail(EXIT_BAD_INPUT, "PyYAML missing. Fix: pip install pyyaml")
    try:
        with open(args.spec, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        fail(EXIT_BAD_INPUT, f"cannot read {args.spec}: {exc}")
    path = args.index or current_index_path()
    snap = load_index(path) if os.path.exists(path) else None
    spec, errors = normalise(raw or {}, snap)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        print("spec: INVALID, nothing written")
        sys.exit(EXIT_BAD_INPUT)
    write_json(args.out, spec)
    for day in spec["days"]:
        minutes = sum(i["planned_minutes"] for i in day["items"])
        print(f"day {day['day']}: {len(day['items'])} items, {minutes} planned min, "
              f"{day['start']}-{day['computed_end']} (frame {day['start']}-{day['end']})")
    for warning in spec["warnings"]:
        print(f"WARN: {warning}")
    print(f"spec_hash {spec['spec_hash']} -> {args.out}")


if __name__ == "__main__":
    main()
