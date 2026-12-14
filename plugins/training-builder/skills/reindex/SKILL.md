---
name: reindex
description: Index or re-index the Foundry training master deck. Use when the maintainer asks to index the master, re-index after editing it, check what changed in the master, or review and validate slide index entries. Works on the library in this repository (one file per slide) and uses git to detect changes.
---

# Index and re-index the master deck

The library is one Markdown file per slide in `library/slides/<objectId>.md`. Its YAML header is the index entry; its body is extracted from the master and must never be edited by hand. `library/deck.yaml` holds the slide order and the master's revision. Git history is the record of every index change.

Scripts live in `${CLAUDE_PLUGIN_ROOT}/scripts`. The master deck's ID is in `library/master.yaml`.

Run this flow in order. Stop and tell the maintainer if any step fails; never write half a result.

## 1. Start clean

Run `git status --porcelain library/`. If there are uncommitted changes, show them and ask whether to commit or discard them first. A re-index compares against the last commit, so leftovers would be misread as master changes.

## 2. Get the master as JSON

Read `presentation_id` from `library/master.yaml`. Run `mkdir -p .tb` first.

- If a Google Slides connector tool that reads a whole presentation is available (for example `read_presentation`), call it for that ID without a field mask, save the full JSON response to `.tb/master.json`, and check it has a `slides` list.
- Otherwise run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/fetch_presentation.py --id <ID> --out .tb/master.json`. If it fails with a missing OAuth client, show the setup steps from the script's header.

`.tb/` is git-ignored.

## 3. Extract

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/extract.py --presentation .tb/master.json --library library/
```

## 4. Classify

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/reindex.py --library library/
```

It prints counts and a JSON report: `to_draft` (new slides, or slides never drafted), `to_recheck` (changed bodies), `retired`, `pending_review` (drafted earlier, not yet validated). The script has already set statuses (`draft`, `changed`, `retired`). Tell the maintainer the counts in one line before drafting.

On the very first run every slide is new. With 100+ slides, draft in batches of about 20 and show progress.

## 5. Draft headers

Read `references/index-schema.md` first. Then:

- **`to_draft`:** read the slide file's body and fill every field in the schema. Leave `status: draft`. Do not set `validated_by` or `last_validated`.
- **`to_recheck`:** run `git diff -- library/slides/<id>.md` to see what changed in the body. Update only fields the change affects (usually `title`, `summary`, `topics`, `foundry_features`, `est_minutes`, `domain_specific`). Keep fields a person set (`level`, `modules`, `notes`, `slide_id`) unless the change makes them wrong; if so, change them and say why. Leave `status: changed`.
- **`retired`:** nothing to draft. List them for the maintainer.

Never change a slide body. Never set `status: valid` on your own.

The report's `client_term_hits` lists terms from `library/config/client_terms.yaml` found in new or changed slides. Note each hit in that slide's `notes`. Also flag in `notes` any client name, client system, real person or real data you notice that is not in the list yet, and suggest adding it to `client_terms.yaml`.

## 6. Check

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/reindex.py --library library/ --check
```

Fix every problem in the headers you drafted. Problems in headers a person wrote: report them, don't fix.

## 7. Review with the maintainer

Summarise: counts, then one line per changed slide saying what changed, then any client-term hits. Offer to walk through drafts one by one. When the maintainer confirms a slide is right, set `status: valid`, `validated_by: <their name>`, `last_validated: <today, YYYY-MM-DD>`. Validate several at once only when they say so explicitly.

## 8. Commit

When the maintainer agrees, commit everything under `library/` with a message like:

```
reindex: 3 new, 5 changed, 1 retired (master revision <revision_id>)
```

Commit only when asked or when the maintainer confirms. Push only when asked.
