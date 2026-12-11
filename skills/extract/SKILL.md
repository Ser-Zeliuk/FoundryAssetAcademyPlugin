---
name: extract
description: Maintainer task for the Foundry Training Builder. Reads the master slide deck through the Google Slides connector, drafts one index row per slide (summary, topics, modules, level, personas, depth, variants, minutes) and writes the draft slide index workbook plus a cleanup list for the master. Use it to create the index for the first time or to re-index after slides were added to the master.
---

# /extract: master deck → draft slide index (Phase 1)

Read `../../references/connectors.md` first. This skill **reads** the master and
never writes to it. Everything it drafts has status `draft`; only a named
reviewer sets `valid` in the Sheet (rule I-4).

## Steps

1. Run /verify without `--need-index`.
2. **Read the master** with the text-extraction field mask, in deck order.
   If the result is too large, read in chunks and save them as
   `WORK/extract/chunk_01.json`, `chunk_02.json`, … in deck order.
3. `python3 SCRIPTS/slides_extract.py WORK/extract/chunk_*.json --out WORK/extract/extract.json --report WORK/extract/cleanup.md`
   Check the counts against what is known about the master (Dec 2026: 148
   slides, about 33 "used" markers, 132 ID labels, 98 Backup labels, 11
   placeholders, client references on slides 7 and 84). A large gap means a
   chunk is missing or truncated: re-read before going on.
4. **Draft the fields** from `extract.json` (text and notes only, no
   thumbnails unless a slide is text-free). Write `WORK/extract/drafts.json`:
   ```json
   {"slides": [{"master_object_id": "g2f4a…", "slide_id": "PIP-014", "summary": "1-2 sentences",
                "slide_type": "concept|how-to|demo|exercise intro|divider|recap|agenda|team|title",
                "level": "beginner|intermediate|advanced", "topics": ["pipeline-builder"],
                "modules": ["M1"], "personas": ["data engineer"], "foundry_features": ["Pipeline Builder"],
                "shelf_life": "stable|volatile", "origin": "Unit8|Cre-derived|Palantir docs",
                "domain_specific": "yes|no", "domain": "medtech", "domain_replace": "what to swap",
                "depth": "core|bonus|backup", "variant_group": "VG-03", "variant": "presenter|reference",
                "template_kind": "daily_agenda|weekly_agenda|divider|team|gap", "est_minutes": 3,
                "prerequisites": ["PIP-010"], "source_deck": "<file id>", "source_page": 12}],
    "topics": [{"topic_id": "pipeline-builder", "module_id": "M1", "label": "Pipeline Builder",
                "synonyms": ["data integration", "ETL"]}]}
   ```
   - slide_id: `<MODULE PREFIX>-<nnn>` (PIP, ONT, AIP, GOV, CON, QUI, PRO, GEN for generated), stable once reviewed;
     keep the `notes_tag` when one exists.
   - Modules: M1 basics and pipelines, M2 Ontology and Workshop, M3 AIP and Automate,
     M4 Governance, M5 Data connections and streaming, M6 Quiver and time series, M7 Pro-code.
   - Use a controlled topic vocabulary (kebab-case), each with synonyms a client curriculum might use.
   - Pair the known dense/light variants: 14/15, 30/31, 43/44, 45/46, 47/48, 54/55, 77/78, 91/93, 97/98
     (dense = reference, light = presenter); the AI capability progression on 11, 33 and 70 is one group.
   - `depth=backup` where the slide carries a "Backup" label; agendas/dividers/team slides get `template_kind`
     only once they are rebuilt as `{{token}}` templates (until then: slide_type agenda/divider, not generated).
   - Mark domain-bound content (medtech devices, MDR reportability, a named site, the BSCI container and shift
     story) `domain_specific=yes` with what to replace.
   - Never fill review fields (`last_validated`, `client_refs_checked`, `screenshots_checked`); the script drops them.
4b. **Client references the registry doesn't know yet.** The script only finds listed terms. Read every slide's
   text and notes for anything that identifies a client: company and product names, people, sites and plants,
   internal systems and platforms (e.g. "Stargate", a ServiceNow request flow), project names, real figures,
   client-specific processes. Add each to that slide's `"client_refs_found": [{"term": "…", "kind":
   "client|person|site|system|platform|project|data", "client": "<whose>", "where": "text|notes|picture"}]`.
   Use the exact spelling on the slide; one entry per distinct term.
4c. **Screenshots.** For slides with pictures (`images > 0` in `extract.json`), look at
   `read_slide_page_thumbnail` and report names, logos, e-mail addresses or real data you can read in the
   picture the same way (`"where": "picture"`). Work through them in batches and say how many you checked;
   if you stop early, say which positions are unchecked. You only *propose*: a person still sets
   `screenshots_checked` and `client_refs_checked` in the Sheet. Don't mark anything as clean.
5. `python3 SCRIPTS/index_draft.py --extract WORK/extract/extract.json --drafts WORK/extract/drafts.json --out WORK/extract/Foundry_Slide_Index.xlsx`
   On a re-run, add `--existing <current snapshot>`: reviewed rows are kept,
   matched on `master_object_id` (I-6), and slides gone from the master become `retired`.
6. **Upload** (ask the user first): `create_file` the xlsx into `00_Master Templates`
   (`config/drive_folders.json` → `master_templates`) as a Google Sheet titled
   "Foundry Slide Index". Give the user the link and the new file ID for
   `config/index_sheet_id.txt`. A re-run uploads a new draft for the maintainer to merge;
   never overwrite the live index.
7. Give the user `cleanup.md`, the maintainer's list for the master: registry hits, client terms on
   layouts and masters (they reach every slide), curation markers to delete, `<client …>` placeholders to
   convert to `[Client]` tokens, pictures that need a visual check, slides without a `[[XXX-nnn]]` notes tag.
   Add the references you found in 4b/4c per slide. Slides marked `client_refs=yes` can't be used in another
   client's training until a reviewer sanitises them in the master and sets `client_refs=no` with
   `client_refs_checked` (date + reviewer). New terms you proposed are in the Client registry tab
   with the note "proposed by /extract": the maintainer confirms or deletes them.

Report the counts, the number of drafted rows, rows without a summary, and the
fact that every row is a draft awaiting review.
