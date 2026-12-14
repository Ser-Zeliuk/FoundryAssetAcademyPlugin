#!/usr/bin/env python3
"""Stage 1 of slide selection: filter the index per agenda item. Never ranks, never truncates.

    python3 scripts/candidates.py --spec .ftb/<training>/spec.json --out .ftb/<training>/candidates.json
    python3 scripts/candidates.py --spec ... --out ... --widen d1-i03    # widen one item

Per item, buckets:
  strict      topic match, at or below the level, not backup
  above_level topic match, above the spec level (used only when the item opts in, D-2)
  backup      topic match, depth=backup (offered per topic, decided by the trainer)
  widened     no topic match, but same module as the item's topics or item words in the
              title/summary; strict=no. Added automatically when strict has fewer than 3 rows.
Dropped: generated and retired slides, slides whose topics are all excluded.
Every row carries domain_match (neutral / yes / no against the client's domain) and
foreign_client_terms (another client's names still on the slide: unusable until sanitised).
Claude judges every bucket on the summaries (stage 2); a thin strict set is not a gap.

Exit codes: 0 ok, 2 bad input.
"""

import argparse
import re

from ftb_common import (domain_match, foreign_terms, is_yes, level_rank, load_json_loose, load_valid_index,
                        registry_clients, write_json)

COMPACT = ["slide_id", "title", "summary", "slide_type", "level", "depth", "status", "est_minutes",
           "variant_group", "variant", "domain_specific", "domain"]
STOP = {"and", "the", "of", "to", "in", "for", "with", "a", "an", "on", "intro", "introduction", "basics"}


def compact(row, ctx, strict=True):
    out = {key: row.get(key, "") for key in COMPACT}
    out["topics"] = row.get("topics", [])
    out["strict"] = "yes" if strict else "no"
    personas = {p.lower() for p in row.get("personas", [])}
    spec_personas = set(ctx["personas"])
    out["persona_overlap"] = "yes" if not spec_personas or not personas or personas & spec_personas else "no"
    out["domain_match"] = domain_match(row, ctx["domain"])
    out["foreign_client_terms"] = foreign_terms(row, ctx["client"], ctx["clients"])
    return out


def words(text):
    return {w for w in re.findall(r"[a-z0-9][a-z0-9-]+", str(text).lower()) if w not in STOP and len(w) > 2}


def select(spec, snap, widen_items):
    training = spec["training"]
    ctx = {"personas": training["personas"], "domain": training["domain"], "client": training["client"],
           "clients": registry_clients(snap)}
    spec_rank = level_rank(training["level"])
    excluded_topics = set(training["exclude_topics"])
    topic_module = {t["topic_id"]: t.get("module_id") for t in snap.get("topics", [])}
    pool, dropped = [], {"generated": 0, "retired": 0, "excluded": 0}
    for row in snap["slides"]:
        if is_yes(row.get("generated")):
            dropped["generated"] += 1
        elif str(row.get("status")).lower() == "retired":
            dropped["retired"] += 1
        elif row.get("topics") and set(row["topics"]) <= excluded_topics:
            dropped["excluded"] += 1
        else:
            pool.append(row)

    result = {}
    for day in spec["days"]:
        for item in day["items"]:
            wanted = set(item["topic_ids"]) or set(item["topics"])
            buckets = {"strict": [], "above_level": [], "backup": [], "widened": []}
            matched_ids = set()
            for row in pool:
                if not wanted & set(row.get("topics", [])):
                    continue
                matched_ids.add(row["slide_id"])
                rank = level_rank(row.get("level"))
                if str(row.get("depth")).lower() == "backup":
                    buckets["backup"].append(compact(row, ctx))
                elif rank is not None and spec_rank is not None and rank > spec_rank:
                    buckets["above_level"].append(compact(row, ctx))
                else:
                    buckets["strict"].append(compact(row, ctx))
            if len(buckets["strict"]) < 3 or item["item_id"] in widen_items:
                modules = {topic_module.get(t) for t in wanted} - {None, ""}
                item_words = words(item["title"] + " " + " ".join(item["topics"]))
                for row in pool:
                    if row["slide_id"] in matched_ids:
                        continue
                    same_module = modules & set(row.get("modules", []))
                    text_hit = item_words & words(f"{row.get('title')} {row.get('summary')} "
                                                  + " ".join(row.get("topics", [])))
                    if same_module or text_hit:
                        buckets["widened"].append(compact(row, ctx, strict=False))
            result[item["item_id"]] = {"title": item["title"], "block": item["block"],
                                       "topic_ids": item["topic_ids"], **buckets}
    return result, dropped, len(pool)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--index", help="index version file (default .ftb/index/current.json)")
    parser.add_argument("--widen", action="append", default=[], help="item_id to widen regardless of count")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    spec = load_json_loose(args.spec)
    snap = load_valid_index(args.index)
    result, dropped, pool = select(spec, snap, set(args.widen))
    write_json(args.out, result)
    print(f"searched {len(snap['slides'])} slides, pool {pool} "
          f"(dropped generated {dropped['generated']}, retired {dropped['retired']}, excluded {dropped['excluded']})")
    for item_id, found in result.items():
        rows = [r for key in ("strict", "above_level", "backup", "widened") for r in found[key]]
        other_domain = sum(1 for r in rows if r["domain_match"] == "no")
        foreign = sum(1 for r in rows if r["foreign_client_terms"])
        print(f"{item_id} {found['title'][:40]!r}: strict {len(found['strict'])}, "
              f"above_level {len(found['above_level'])}, backup {len(found['backup'])}, "
              f"widened {len(found['widened'])}; other-domain {other_domain}, other-client refs {foreign}")
    print(f"candidates: {args.out}")


if __name__ == "__main__":
    main()
